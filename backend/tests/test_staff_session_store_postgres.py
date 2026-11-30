"""Real PostgreSQL certification for the isolated staff session store."""
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4
from threading import Barrier

import psycopg
from psycopg import sql
import pytest

from backend.app.staff_session_store import PostgresStaffSessionStore
from backend.app.loanhub_staff_verifier import StaffVerificationTemporary

URL = os.getenv("BATLOKOA_LINK_TEST_POSTGRES_URL")
pytestmark = pytest.mark.skipif(not URL, reason="Disposable PostgreSQL URL not configured")
KEYS = {"old": b"a" * 32, "new": b"b" * 32}


@pytest.fixture
def connect():
    schema = "test_staff_session_" + uuid4().hex
    with psycopg.connect(URL, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            def open_connection():
                return psycopg.connect(URL, options=f"-c search_path={schema} -c statement_timeout=10000")
            with open_connection() as conn:
                conn.execute(Path("backend/app/staff_session_schema.sql").read_text())
            yield open_connection
        finally:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def store(connect, active="old", keys=KEYS, capacity=100):
    return PostgresStaffSessionStore(connect, keys=keys, active_key_id=active,
                                     max_sessions=capacity)


def test_restart_and_revocation(connect):
    first = store(connect)
    session, csrf = first.issue("synthetic-access-token", 600)
    original = first.resolve(session)
    second = store(connect)
    assert second.resolve(session) == original
    assert original.access_token == "synthetic-access-token"
    assert original.csrf_token == csrf
    with connect() as conn:
        digest, encrypted = conn.execute(
            "SELECT session_digest, encrypted_record FROM staff_gateway_sessions"
        ).fetchone()
        assert len(digest) == 32
        for value in (session, csrf, original.access_token):
            assert value.encode() not in bytes(encrypted)
            assert value.encode() != bytes(digest)
    second.revoke(session)
    assert first.resolve(session) is None
    second.revoke(session)


def test_rotation_and_missing_key(connect):
    session, _ = store(connect).issue("old-token", 600)
    rotated = store(connect, active="new")
    assert rotated.resolve(session).access_token == "old-token"
    fresh, _ = rotated.issue("new-token", 600)
    without_old = store(connect, active="new", keys={"new": KEYS["new"]})
    assert without_old.resolve(fresh).access_token == "new-token"
    with pytest.raises(StaffVerificationTemporary):
        without_old.resolve(session)


def test_ciphertext_tampering_and_record_binding(connect):
    engine = store(connect)
    a, _ = engine.issue("first-token", 600)
    b, _ = engine.issue("second-token", 600)
    with connect() as conn:
        conn.execute("""UPDATE staff_gateway_sessions AS dst
            SET nonce=src.nonce, encrypted_record=src.encrypted_record
            FROM staff_gateway_sessions AS src
            WHERE dst.session_digest=%s AND src.session_digest=%s""",
            (engine._digest(a), engine._digest(b)))
    assert engine.resolve(a) is None
    assert engine.resolve(b).access_token == "second-token"
    with connect() as conn:
        conn.execute("""UPDATE staff_gateway_sessions
            SET encrypted_record=set_byte(encrypted_record,0,
                get_byte(encrypted_record,0) # 1)
            WHERE session_digest=%s""", (engine._digest(b),))
    assert engine.resolve(b) is None


def test_expired_sessions_cleanup(connect):
    engine = store(connect, capacity=1)
    session, _ = engine.issue("expired-token", 600)
    with connect() as conn:
        conn.execute("""UPDATE staff_gateway_sessions
            SET issued_at=clock_timestamp()-interval '2 minutes',
                expires_at=clock_timestamp()-interval '1 minute'""")
    assert engine.resolve(session) is None
    fresh, _ = engine.issue("fresh-token", 600)
    assert engine.resolve(fresh).access_token == "fresh-token"
    with connect() as conn:
        assert conn.execute("SELECT count(*) FROM staff_gateway_sessions").fetchone()[0] == 1


def test_concurrent_capacity(connect):
    barrier = Barrier(2, timeout=10)
    def attempt():
        engine = store(connect, capacity=1)
        barrier.wait()
        try:
            return engine.issue("test-token", 600)[0]
        except StaffVerificationTemporary:
            return None
    with ThreadPoolExecutor(max_workers=2) as executor:
        jobs = [executor.submit(attempt) for _ in range(2)]
        sessions = [job.result(timeout=20) for job in jobs]
    assert sum(x is not None for x in sessions) == 1


def test_database_failure_is_not_unauthenticated():
    def unavailable():
        raise psycopg.OperationalError("synthetic unavailable database")
    engine = store(unavailable)
    with pytest.raises(StaffVerificationTemporary):
        engine.issue("token", 600)
    for operation in (engine.resolve, engine.revoke):
        with pytest.raises(StaffVerificationTemporary):
            operation("a" * 43)
    assert engine.resolve("invalid") is None


def test_invalid_configuration_and_grants(connect):
    with pytest.raises(ValueError):
        store(connect, keys={"old": b"short"})
    engine = store(connect)
    for ttl in (0, 601, True):
        with pytest.raises(ValueError):
            engine.issue("token", ttl)
