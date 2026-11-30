import base64
import json

import pytest

from backend.app import staff_session_bootstrap as bootstrap
from backend.app.staff_session_store import PostgresStaffSessionStore


@pytest.fixture
def config(tmp_path, monkeypatch):
    path = tmp_path / "keys.json"
    path.write_text(json.dumps({
        "active_key_id": "test-v1",
        "keys": {"test-v1": base64.b64encode(b"x" * 32).decode()},
    }))
    path.chmod(0o600)
    monkeypatch.setattr(bootstrap, "KEY_PATH", str(path))
    env = {
        "BATLOKOA_STAFF_SESSION_MODE": bootstrap.MODE,
        "BATLOKOA_STAFF_SESSION_ACK": bootstrap.ACK,
        "BATLOKOA_ATTENDANCE_MODE": "reviewed_staging",
        "BATLOKOA_ATTENDANCE_ACK": "STAGING_ATTENDANCE_WRITES_AND_DISCLOSED_MONITORING",
        "BATLOKOA_STAFF_SESSION_DATABASE_URL":
            "postgresql://batlokoa_staff_session_gateway:synthetic@batlokoa-attendance-stage-db/batlokoa_staff_sessions_stage",
    }
    return env, path


def test_default_disabled():
    assert bootstrap.configure_persistent_staff_sessions({}) is None


def test_valid_configuration_no_connection(config, monkeypatch):
    env, _ = config
    def forbidden(*args, **kwargs):
        pytest.fail("Bootstrap must not connect to database")
    monkeypatch.setattr(bootstrap.psycopg, "connect", forbidden)
    assert isinstance(bootstrap.configure_persistent_staff_sessions(env),
                      PostgresStaffSessionStore)


@pytest.mark.parametrize("name,value", [
    ("BATLOKOA_STAFF_SESSION_MODE", "production"),
    ("BATLOKOA_STAFF_SESSION_ACK", ""),
    ("BATLOKOA_ATTENDANCE_MODE", ""),
    ("BATLOKOA_ATTENDANCE_ACK", ""),
    ("BATLOKOA_OWNER_LOGIN_LOANHUB_ACTIVE_MEMBERSHIP", "true"),
    ("BATLOKOA_STAFF_SESSION_DATABASE_URL", ""),
    ("BATLOKOA_STAFF_SESSION_DATABASE_URL", "postgresql://postgres:x@batlokoa-attendance-stage-db/batlokoa_staff_sessions_stage"),
    ("BATLOKOA_STAFF_SESSION_DATABASE_URL", "postgresql://batlokoa_staff_session_gateway:x@production/batlokoa_staff_sessions_stage"),
    ("BATLOKOA_STAFF_SESSION_DATABASE_URL", "postgresql://batlokoa_staff_session_gateway:x@batlokoa-attendance-stage-db/batlokoa_attendance_stage"),
    ("BATLOKOA_STAFF_SESSION_DATABASE_URL", "postgresql://batlokoa_staff_session_gateway:x@batlokoa-attendance-stage-db/batlokoa_staff_sessions_stage?options=-csearch_path%3Dother"),
])
def test_reject_unsafe_configuration(config, name, value):
    env, _ = config
    env[name] = value
    with pytest.raises(ValueError):
        bootstrap.configure_persistent_staff_sessions(env)


def test_reject_public_key_file(config):
    env, path = config
    path.chmod(0o644)
    with pytest.raises(ValueError):
        bootstrap.configure_persistent_staff_sessions(env)


def test_reject_symlink(config, monkeypatch, tmp_path):
    env, path = config
    link = tmp_path / "link.json"
    link.symlink_to(path)
    monkeypatch.setattr(bootstrap, "KEY_PATH", str(link))
    with pytest.raises(ValueError):
        bootstrap.configure_persistent_staff_sessions(env)


@pytest.mark.parametrize("content", [
    "{}",
    "{invalid",
    '{"active_key_id":"missing","keys":{}}',
    '{"active_key_id":"test","keys":{"test":"bad!"}}',
    '{"active_key_id":"test","keys":{"test":"YQ=="}}',
])
def test_reject_bad_key_ring(config, content):
    env, path = config
    path.write_text(content)
    with pytest.raises(ValueError):
        bootstrap.configure_persistent_staff_sessions(env)


def test_reject_missing_file(config):
    env, path = config
    path.unlink()
    with pytest.raises(ValueError):
        bootstrap.configure_persistent_staff_sessions(env)
