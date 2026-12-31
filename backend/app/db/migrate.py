"""Minimal SQL migration runner (psycopg 3). Replaces Alembic.

Applies backend/sql/NNNN_name.sql files in lexical order, each in its own transaction, and records them in
schema_migrations. A Postgres advisory lock serialises concurrent runners (several replicas, or compose
restarts). Forward-only: to change the schema, add a new numbered file; never edit an applied one.

Usage:  python -m app.db.migrate            (reads MIGRATE_DSN, falling back to CHECKPOINT_DSN)
"""
from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path

import psycopg

SQL_DIR = Path(__file__).resolve().parents[2] / "sql"
LOCK_KEY = 727002  # distinct from the LangGraph checkpointer setup lock (727001)


def dsn() -> str:
    value = os.environ.get("MIGRATE_DSN") or os.environ.get("CHECKPOINT_DSN")
    if not value:
        sys.exit("MIGRATE_DSN (or CHECKPOINT_DSN) is not set")
    return value


def main() -> None:
    files = sorted(SQL_DIR.glob("[0-9][0-9][0-9][0-9]_*.sql"))
    if not files:
        sys.exit(f"no migrations found in {SQL_DIR}")

    with psycopg.connect(dsn(), autocommit=True) as conn:
        conn.execute("SELECT pg_advisory_lock(%s)", (LOCK_KEY,))
        try:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS schema_migrations (
                       version    text PRIMARY KEY,
                       checksum   text NOT NULL,
                       applied_at timestamptz NOT NULL DEFAULT now())"""
            )
            applied = {r[0]: r[1] for r in conn.execute("SELECT version, checksum FROM schema_migrations")}

            for path in files:
                sql = path.read_text(encoding="utf-8")
                checksum = hashlib.sha256(sql.encode()).hexdigest()
                if path.stem in applied:
                    if applied[path.stem] != checksum:
                        sys.exit(f"{path.name} was modified after being applied; add a new migration instead")
                    continue
                print(f"applying {path.name}", flush=True)
                with conn.transaction():
                    conn.execute(sql)  # multi-statement script, no parameters
                    conn.execute(
                        "INSERT INTO schema_migrations (version, checksum) VALUES (%s, %s)",
                        (path.stem, checksum),
                    )
        finally:
            conn.execute("SELECT pg_advisory_unlock(%s)", (LOCK_KEY,))
    print("migrations up to date", flush=True)


if __name__ == "__main__":
    main()
