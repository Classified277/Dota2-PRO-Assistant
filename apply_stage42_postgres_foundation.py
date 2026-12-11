"""Stage 42: additive PostgreSQL migration foundation; SQLite remains default."""
from __future__ import annotations
from pathlib import Path
import textwrap

ROOT = Path(__file__).resolve().parent
FILES = {
"license_server/postgres_backend.py": r'''
"""PostgreSQL migration foundation. SQLite remains the default runtime backend."""
from __future__ import annotations
import argparse
import hashlib
import os
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

MIGRATIONS_DIR = Path(__file__).with_name("migrations")
LOCK_ID = 0x443250524F415353


class PostgresConfigurationError(ValueError):
    pass


class MigrationDriftError(RuntimeError):
    pass


def validate_database_url(database_url: str | None = None) -> str:
    value = (database_url or os.getenv("LICENSE_SERVER_DATABASE_URL") or "").strip()
    if not value:
        raise PostgresConfigurationError("LICENSE_SERVER_DATABASE_URL is not configured")
    parsed = urlsplit(value)
    if parsed.scheme not in {"postgres", "postgresql"} or not parsed.hostname:
        raise PostgresConfigurationError("A valid postgresql:// URL is required")
    sslmode = (parse_qs(parsed.query).get("sslmode") or [""])[0].lower()
    if parsed.hostname.lower() not in {"localhost", "127.0.0.1", "::1"} and sslmode != "verify-full":
        raise PostgresConfigurationError("Remote PostgreSQL connections must use sslmode=verify-full")
    if parsed.password is None:
        raise PostgresConfigurationError("Database URL must include credentials")
    return value


def migration_plan() -> list[tuple[str, str, str]]:
    if not MIGRATIONS_DIR.is_dir():
        raise RuntimeError("PostgreSQL migrations directory is missing")
    result = []
    for path in sorted(MIGRATIONS_DIR.glob("[0-9][0-9][0-9][0-9]_*.sql")):
        sql = path.read_text(encoding="utf-8").strip()
        if not sql or not sql.endswith(";"):
            raise RuntimeError(f"Migration is empty or incomplete: {path.name}")
        result.append((path.name, hashlib.sha256(sql.encode("utf-8")).hexdigest(), sql))
    if not result:
        raise RuntimeError("No PostgreSQL migrations were found")
    return result


def _connect_factory(connect):
    if connect is not None:
        return connect
    try:
        import psycopg
    except ImportError as exc:
        raise RuntimeError("Install license_server requirements to use PostgreSQL") from exc
    return psycopg.connect


def migrate(database_url: str | None = None, connect=None) -> list[str]:
    dsn = validate_database_url(database_url)
    applied_now = []
    with _connect_factory(connect)(dsn, connect_timeout=5) as conn:
        conn.execute("SELECT pg_advisory_lock(%s)", (LOCK_ID,))
        try:
            with conn.transaction():
                conn.execute("""CREATE TABLE IF NOT EXISTS schema_migrations (
                    version TEXT PRIMARY KEY,
                    checksum CHAR(64) NOT NULL,
                    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
                )""")
            for version, checksum, sql in migration_plan():
                with conn.transaction():
                    row = conn.execute(
                        "SELECT checksum FROM schema_migrations WHERE version = %s",
                        (version,),
                    ).fetchone()
                    if row:
                        if row[0].strip() != checksum:
                            raise MigrationDriftError(f"Applied migration was modified: {version}")
                        continue
                    conn.execute(sql, prepare=False)
                    conn.execute(
                        "INSERT INTO schema_migrations(version, checksum) VALUES (%s, %s)",
                        (version, checksum),
                    )
                    applied_now.append(version)
        finally:
            conn.execute("SELECT pg_advisory_unlock(%s)", (LOCK_ID,))
    return applied_now


def migration_status(database_url: str | None = None, connect=None) -> dict:
    dsn = validate_database_url(database_url)
    with _connect_factory(connect)(dsn, connect_timeout=5) as conn:
        exists = conn.execute("SELECT to_regclass('public.schema_migrations')").fetchone()[0]
        applied = {}
        if exists:
            rows = conn.execute(
                "SELECT version, checksum FROM schema_migrations ORDER BY version"
            ).fetchall()
            applied = {version: checksum.strip() for version, checksum in rows}
    plan = migration_plan()
    expected = {version: checksum for version, checksum, _ in plan}
    return {
        "pending": sorted(set(expected) - set(applied)),
        "drifted": sorted(v for v in set(expected) & set(applied) if expected[v] != applied[v]),
        "unknown": sorted(set(applied) - set(expected)),
        "applied": sorted(applied),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Dota 2 PRO Assistant PostgreSQL migrations")
    parser.add_argument("command", choices=("migrate", "status"))
    command = parser.parse_args().command
    if command == "migrate":
        done = migrate()
        print("Applied migrations: " + (", ".join(done) if done else "none"))
        return 0
    status = migration_status()
    print(status)
    return 1 if status["drifted"] or status["unknown"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
''',
"license_server/migrations/0001_accounts.sql": r'''
CREATE TABLE license_accounts (
 account_id UUID PRIMARY KEY,
 steam_id TEXT UNIQUE,
 tier TEXT NOT NULL CHECK (tier IN ('free','pro','pro_plus')),
 status TEXT NOT NULL CHECK (status IN ('active','suspended','closed')),
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
''',
"license_server/migrations/0002_license_keys.sql": r'''
CREATE TABLE license_keys (
 key_id UUID PRIMARY KEY,
 account_id UUID NOT NULL REFERENCES license_accounts(account_id) ON DELETE RESTRICT,
 key_hash BYTEA NOT NULL UNIQUE,
 status TEXT NOT NULL CHECK (status IN ('active','revoked','expired')),
 max_devices INTEGER NOT NULL DEFAULT 1 CHECK (max_devices BETWEEN 1 AND 100),
 expires_at TIMESTAMPTZ,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 revoked_at TIMESTAMPTZ
);
''',
"license_server/migrations/0003_device_bindings.sql": r'''
CREATE TABLE license_devices (
 device_id UUID PRIMARY KEY,
 account_id UUID NOT NULL REFERENCES license_accounts(account_id) ON DELETE RESTRICT,
 fingerprint_hash BYTEA NOT NULL,
 activated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 deactivated_at TIMESTAMPTZ
);
''',
"license_server/migrations/0004_device_indexes.sql": r'''
CREATE UNIQUE INDEX license_devices_active_fingerprint_uq
ON license_devices(account_id, fingerprint_hash) WHERE deactivated_at IS NULL;
''',
"license_server/migrations/0005_audit_events.sql": r'''
CREATE TABLE license_audit_events (
 event_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 account_id UUID REFERENCES license_accounts(account_id) ON DELETE SET NULL,
 device_id UUID REFERENCES license_devices(device_id) ON DELETE SET NULL,
 event_type TEXT NOT NULL,
 ip_hash BYTEA,
 details JSONB NOT NULL DEFAULT '{}'::jsonb,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
''',
"license_server/migrations/0006_audit_indexes.sql": r'''
CREATE INDEX license_audit_events_created_at_idx ON license_audit_events(created_at DESC);
''',
"tests/test_license_server_stage42_postgres.py": r'''
from pathlib import Path
import hashlib
import pytest
from license_server import postgres_backend as pg


def test_remote_postgres_requires_verified_tls():
    with pytest.raises(pg.PostgresConfigurationError, match="verify-full"):
        pg.validate_database_url("postgresql://user:pass@db.example.com:5432/licenses")


def test_local_postgres_url_is_accepted():
    url = "postgresql://user:pass@localhost:5432/licenses"
    assert pg.validate_database_url(url) == url


@pytest.mark.parametrize("url", ["", "sqlite:///license.db", "postgresql:///missing-user"])
def test_invalid_urls_are_rejected(url):
    with pytest.raises(pg.PostgresConfigurationError):
        pg.validate_database_url(url)


def test_migration_manifest_has_stable_checksums():
    plan = pg.migration_plan()
    assert len(plan) >= 6
    assert [item[0] for item in plan] == sorted(item[0] for item in plan)
    for name, checksum, sql in plan:
        assert len(checksum) == 64
        assert hashlib.sha256(sql.encode("utf-8")).hexdigest() == checksum
        assert sql.endswith(";")


def test_postgres_backend_is_additive():
    source = (Path(__file__).parents[1] / "license_server" / "postgres_backend.py").read_text(encoding="utf-8")
    assert "SQLite remains the default runtime backend" in source
''',
"POSTGRES_MIGRATIONS_STAGE42_RU.md": r'''
# Stage 42 — PostgreSQL и миграции

Добавлен отдельный PostgreSQL migration runner на psycopg 3: версионированные SQL-миграции, SHA-256 checksum, обнаружение изменения уже применённой миграции, advisory lock и транзакционное применение. Целевая схема включает аккаунты, лицензии, устройства и аудит.

SQLite остаётся действующим runtime backend. Этот этап не переключает API и не переносит существующие данные автоматически: сначала необходимо сверить фактическую SQLite-схему и сопоставить все операции сервиса.

Для удалённой БД обязателен sslmode=verify-full. DSN/пароль не сохранять в репозитории, клиенте или логах. Для production также нужны отдельный DB-пользователь с минимальными правами, сетевые ограничения, secret manager и проверенные резервные копии.

После установки license_server/requirements.txt:
- python -m license_server.postgres_backend status
- python -m license_server.postgres_backend migrate
- python -m license_server.postgres_backend status
'''
}

req = ROOT / "license_server" / "requirements.txt"
if req.exists():
    current = req.read_text(encoding="utf-8")
    if "psycopg[binary]" not in current:
        req.write_text(current.rstrip() + "\npsycopg[binary]>=3.2,<4\n", encoding="utf-8")

for rel, content in FILES.items():
    target = ROOT / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    normalized = textwrap.dedent(content).lstrip()
    if target.exists():
        if target.read_text(encoding="utf-8") == normalized:
            continue
        raise SystemExit(f"Stage 42 target already exists with different content: {rel}")
    target.write_text(normalized, encoding="utf-8")

print("Stage 42 PostgreSQL migration foundation applied.")
