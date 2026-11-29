"""Install shifts on an existing reviewed staging attendance database only."""
import os
from pathlib import Path

import psycopg

from .staff_attendance_migrate import SCHEMAS


def upgrade(connect):
    root = Path(__file__).resolve().parent
    with connect() as conn:
        with conn.transaction(), conn.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                        ("batlokoa:attendance:schema:v1",))
            cur.execute("SET LOCAL search_path TO public")
            cur.execute("SET LOCAL lock_timeout TO '5s'")
            for schema in SCHEMAS:
                if schema == "staff_work_shift_schema.sql":
                    continue
                # Each existing schema's initial CREATE TABLE must exist.
                import re
                tables = re.findall(r"CREATE TABLE\s+([a-z_]+)\s*\(",
                                    (root / schema).read_text(encoding="utf-8"),
                                    flags=re.IGNORECASE)
                if not tables:
                    raise ValueError("Unrecognized existing schema")
                for table in tables:
                    cur.execute("SELECT to_regclass(%s)", ("public." + table,))
                    if cur.fetchone()[0] is None:
                        raise ValueError("Existing attendance schema incomplete")
            cur.execute("SELECT to_regclass('public.staff_work_shifts')")
            if cur.fetchone()[0] is not None:
                raise ValueError("Shift table already exists; review before retry")
            cur.execute("""SELECT rolname FROM pg_roles
                WHERE rolname='batlokoa_attendance_gateway'
                  AND NOT rolsuper AND NOT rolcreaterole AND NOT rolcreatedb
                  AND NOT rolbypassrls""")
            if cur.fetchone() is None:
                raise ValueError("Restricted staging gateway role required")
            cur.execute((root / "staff_work_shift_schema.sql").read_text(encoding="utf-8"))
            cur.execute("GRANT SELECT, INSERT ON staff_work_shifts TO batlokoa_attendance_gateway")
            cur.execute("""GRANT UPDATE (starts_at, ends_at, grace_minutes, recorded_by, recorded_at)
                ON staff_work_shifts TO batlokoa_attendance_gateway""")


def main():
    if (os.environ.get("BATLOKOA_ATTENDANCE_MODE") != "reviewed_staging"
            or os.environ.get("BATLOKOA_ATTENDANCE_SHIFT_UPGRADE_ACK")
            != "EXISTING_STAGING_SHIFT_SCHEMA_ONLY"):
        raise SystemExit("Explicit existing staging upgrade approval required")
    dsn = os.environ.get("BATLOKOA_ATTENDANCE_MIGRATION_DATABASE_URL")
    if not dsn:
        raise SystemExit("Dedicated staging migration database required")
    try:
        upgrade(lambda: psycopg.connect(dsn, connect_timeout=5))
    except Exception:
        raise SystemExit("Shift upgrade failed; transaction rolled back") from None
    print("Shift schema installed; activation not performed")


if __name__ == "__main__":
    main()
