"""Opt-in durable staff sessions; not wired into the gateway yet.

The caller must first verify LoanHub authentication. Database access and key
provisioning are separate deployment responsibilities.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable, Mapping
from uuid import UUID, uuid4

import psycopg
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .loanhub_staff_verifier import StaffVerificationTemporary


@dataclass(frozen=True)
class PersistentStaffRecord:
    access_token: str
    csrf_token: str
    expires_at: datetime
    logout_event_id: UUID


class PostgresStaffSessionStore:
    """Shared, short-lived sessions with authenticated encryption at rest.

    All workers must use the same database, capacity and key ring. Retain
    retiring keys until their sessions expire; never reuse a key ID.
    """

    def __init__(self, connect: Callable, *, keys: Mapping[str, bytes],
                 active_key_id: str, max_sessions: int = 100):
        if (type(max_sessions) is not int or not 1 <= max_sessions <= 1000
                or not callable(connect)):
            raise ValueError("Invalid session configuration")
        if (not keys or active_key_id not in keys or len(keys) > 16
                or any(not isinstance(k, str)
                       or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", k)
                       or not isinstance(v, bytes) or len(v) != 32
                       for k, v in keys.items())):
            raise ValueError("Invalid session key ring")
        self._connect = connect
        self._keys = {k: AESGCM(v) for k, v in keys.items()}
        self._active = active_key_id
        self._limit = max_sessions

    @staticmethod
    def _digest(session: str) -> bytes | None:
        if (not isinstance(session, str)
                or not re.fullmatch(r"[A-Za-z0-9_-]{43}", session)):
            return None
        return hashlib.sha256(session.encode("ascii")).digest()

    @staticmethod
    def _aad(digest: bytes, key_id: str) -> bytes:
        return b"batlokoa.staff.session.v1\x00" + digest + key_id.encode("ascii")

    def issue(self, token: str, ttl_seconds: int) -> tuple[str, str]:
        if (not isinstance(token, str) or not token.isascii()
                or not 1 <= len(token) <= 16384
                or type(ttl_seconds) is not int or not 1 <= ttl_seconds <= 600):
            raise ValueError("Invalid session grant")
        session, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        digest = self._digest(session)
        try:
            with self._connect() as conn:
                with conn.transaction():
                    # Serialize issuance/capacity checks across workers.
                    conn.execute("SELECT pg_advisory_xact_lock(712305196141)")
                    now = conn.execute("SELECT clock_timestamp()").fetchone()[0]
                    conn.execute("DELETE FROM staff_gateway_sessions WHERE expires_at <= %s", (now,))
                    if conn.execute("SELECT count(*) FROM staff_gateway_sessions").fetchone()[0] >= self._limit:
                        raise StaffVerificationTemporary("Staff session capacity reached")
                    expiry = now + timedelta(seconds=ttl_seconds)
                    payload = json.dumps({"access_token": token, "csrf_token": csrf,
                                          "expires_at": expiry.astimezone(timezone.utc).isoformat(),
                                          "logout_event_id": str(uuid4())},
                                         separators=(",", ":")).encode("utf-8")
                    nonce = secrets.token_bytes(12)
                    ciphertext = self._keys[self._active].encrypt(
                        nonce, payload, self._aad(digest, self._active))
                    conn.execute("""INSERT INTO staff_gateway_sessions
                        (session_digest,key_id,nonce,encrypted_record,issued_at,expires_at)
                        VALUES (%s,%s,%s,%s,%s,%s)""",
                        (digest,self._active,nonce,ciphertext,now,expiry))
        except psycopg.Error:
            raise StaffVerificationTemporary("Staff session storage unavailable") from None
        return session, csrf

    def resolve(self, session: str) -> PersistentStaffRecord | None:
        digest = self._digest(session)
        if digest is None:
            return None
        try:
            with self._connect() as conn:
                row = conn.execute("""SELECT key_id,nonce,encrypted_record,expires_at
                    FROM staff_gateway_sessions WHERE session_digest=%s
                    AND expires_at > clock_timestamp()""", (digest,)).fetchone()
        except psycopg.Error:
            raise StaffVerificationTemporary("Staff session storage unavailable") from None
        if row is None:
            return None
        key_id, nonce, ciphertext, expiry = row
        key = self._keys.get(key_id)
        if key is None:
            raise StaffVerificationTemporary("Staff session key unavailable")
        try:
            payload = json.loads(key.decrypt(bytes(nonce), bytes(ciphertext),
                                             self._aad(digest, key_id)))
            recorded_expiry = datetime.fromisoformat(payload["expires_at"])
            if recorded_expiry != expiry:
                return None
            if not isinstance(payload["access_token"], str) or self._digest(payload["csrf_token"]) is None:
                return None
            return PersistentStaffRecord(payload["access_token"], payload["csrf_token"],
                                         expiry, UUID(payload["logout_event_id"]))
        except (InvalidTag, ValueError, TypeError, KeyError, UnicodeError):
            return None

    def revoke(self, session: str) -> None:
        digest = self._digest(session)
        if digest is None:
            return
        try:
            with self._connect() as conn:
                conn.execute("DELETE FROM staff_gateway_sessions WHERE session_digest=%s", (digest,))
        except psycopg.Error:
            raise StaffVerificationTemporary("Staff session storage unavailable") from None
