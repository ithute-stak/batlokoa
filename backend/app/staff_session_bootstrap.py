"""Explicit opt-in for encrypted staff sessions in approved environments.

Never provisions database roles, keys or schema on startup.
"""
from __future__ import annotations

import base64
import binascii
import json
import os
import stat
from pathlib import Path

import psycopg
from psycopg.conninfo import conninfo_to_dict

from .staff_session_store import PostgresStaffSessionStore

MODE = "reviewed_postgres_staging"
ACK = "ENCRYPTED_STAFF_SESSIONS_STAGING_ONLY"
KEY_PATH = "/run/secrets/batlokoa_staff_session_keys.json"


def configure_persistent_staff_sessions(env):
    mode = env.get("BATLOKOA_STAFF_SESSION_MODE", "")
    if not mode:
        return None
    profiles = {
        MODE: (ACK, "reviewed_staging", "STAGING_ATTENDANCE_WRITES_AND_DISCLOSED_MONITORING",
               "batlokoa-attendance-stage-db", "batlokoa_staff_sessions_stage"),
        "reviewed_postgres_production": (
            "ENCRYPTED_STAFF_SESSIONS_PRODUCTION", "reviewed_production",
            "PRODUCTION_ATTENDANCE_WRITES_AND_DISCLOSED_MONITORING",
            "batlokoa-attendance-prod-db", "batlokoa_staff_sessions_prod"),
    }
    profile = profiles.get(mode)
    if (profile is None or env.get("BATLOKOA_STAFF_SESSION_ACK") != profile[0]
            or env.get("BATLOKOA_ATTENDANCE_MODE") != profile[1]
            or env.get("BATLOKOA_ATTENDANCE_ACK") != profile[2]
            or env.get("BATLOKOA_OWNER_LOGIN_LOANHUB_ACTIVE_MEMBERSHIP") == "true"):
        raise ValueError("Explicit isolated staff session approval required")
    dsn = env.get("BATLOKOA_STAFF_SESSION_DATABASE_URL", "")
    try:
        params = conninfo_to_dict(dsn)
    except psycopg.Error:
        raise ValueError("Invalid staff session database configuration") from None
    if (params.get("host") != profile[3]
            or params.get("dbname") != profile[4]
            or params.get("user") != "batlokoa_staff_session_gateway"
            or not params.get("password")
            or set(params) - {"host", "port", "dbname", "user", "password", "sslmode"}
            or params.get("port", "5432") != "5432"):
        raise ValueError("Restricted isolated staff session database required")

    # Fixed secret mount; no HTTP input or arbitrary environment paths.
    try:
        fd = os.open(KEY_PATH, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as source:
            info = os.fstat(source.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077
                    or info.st_uid not in {0, os.geteuid()}
                    or not 1 <= info.st_size <= 8192):
                raise ValueError("Unsafe staff session key mount")
            raw = source.read(8193)
        if len(raw) > 8192:
            raise ValueError("Staff session key ring too large")
        obj = json.loads(raw)
        if not isinstance(obj, dict) or set(obj) != {"active_key_id", "keys"}:
            raise ValueError("Invalid key ring")
        keys = {k: base64.b64decode(v, validate=True) for k, v in obj["keys"].items()}
        if not isinstance(obj["active_key_id"], str):
            raise ValueError("Invalid active key")
    except (OSError, ValueError, TypeError, AttributeError, KeyError, binascii.Error):
        raise ValueError("Invalid staff session key mount") from None

    # Pin connection options and role; never migrate from the runtime account.
    def connect():
        return psycopg.connect(dsn, connect_timeout=5,
            options="-c statement_timeout=10000 -c lock_timeout=5000 -c search_path=public")

    return PostgresStaffSessionStore(connect, keys=keys,
        active_key_id=obj["active_key_id"], max_sessions=100)
