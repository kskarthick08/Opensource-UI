from pathlib import Path
from uuid import uuid4

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pwdlib import PasswordHash

from app.core.config import get_settings

settings = get_settings()
password_hasher = PasswordHash.recommended()
pool = ConnectionPool(
    conninfo=settings.database_url.get_secret_value(),
    kwargs={"row_factory": dict_row},
    min_size=1,
    max_size=10,
    open=False,
)


def initialize() -> None:
    pool.open(wait=True)
    migrations = Path(__file__).resolve().parents[2] / "migrations"
    with pool.connection() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(412689173)")
        for name in ("001_initial.sql", "002_llm_providers.sql"):
            conn.execute((migrations / name).read_text(encoding="utf-8"))
        if settings.bootstrap_dev_users:
            accounts = (
                (settings.dev_user_email, settings.dev_user_password.get_secret_value(), "Development User", "user"),
                (settings.dev_admin_email, settings.dev_admin_password.get_secret_value(), "Development Admin", "admin"),
            )
            for email, password, name, role in accounts:
                normalized_email = email.strip().lower()
                if conn.execute("SELECT 1 FROM users WHERE email = %s", (normalized_email,)).fetchone():
                    continue
                conn.execute(
                    """INSERT INTO users (id, email, display_name, password_hash, role, email_verified)
                       VALUES (%s, %s, %s, %s, %s, TRUE)
                       ON CONFLICT (email) DO NOTHING""",
                    (uuid4(), normalized_email, name, password_hasher.hash(password), role),
                )
