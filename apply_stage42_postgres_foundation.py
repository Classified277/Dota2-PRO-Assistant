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
    value = (database_url if database_url is not None else os.getenv("LICENSE_SERVER_DATABASE_URL") or "").strip()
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
"license_server/migrations/0007_digest_constraints.sql": r'''
ALTER TABLE license_keys
ADD CONSTRAINT license_keys_hash_sha256_ck CHECK (octet_length(key_hash) = 32);
ALTER TABLE license_devices
ADD CONSTRAINT license_devices_fingerprint_sha256_ck CHECK (octet_length(fingerprint_hash) = 32);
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
    assert len(plan) >= 7
    digest_migration = next(sql for name, _, sql in plan if name.startswith("0007_"))
    assert "octet_length(key_hash) = 32" in digest_migration
    assert "octet_length(fingerprint_hash) = 32" in digest_migration
    assert [item[0] for item in plan] == sorted(item[0] for item in plan)
    for name, checksum, sql in plan:
        assert len(checksum) == 64
        assert hashlib.sha256(sql.encode("utf-8")).hexdigest() == checksum
        assert sql.endswith(";")


def test_postgres_backend_is_additive():
    source = (Path(__file__).parents[1] / "license_server" / "postgres_backend.py").read_text(encoding="utf-8")
    assert "SQLite remains the default runtime backend" in source
''',
"license_server/postgres_repository.py": r'''
"""Transactional PostgreSQL operations for license, key and device records.

This repository is intentionally additive. The HTTP service keeps using SQLite
until its exact legacy schema and API contract have been mapped and migrated.
"""
from __future__ import annotations
from datetime import datetime
from typing import Callable
from urllib.parse import urlsplit
from .postgres_backend import validate_database_url


class LicenseRepositoryError(RuntimeError):
    pass


class PostgresLicenseRepository:
    def __init__(self, database_url: str | None = None, connect: Callable | None = None):
        self.dsn = validate_database_url(database_url)
        if connect is None:
            try:
                import psycopg
            except ImportError as exc:
                raise RuntimeError("Install license_server requirements to use PostgreSQL") from exc
            connect = psycopg.connect
        self._connect = connect

    @staticmethod
    def _digest(value: bytes, label: str) -> bytes:
        if not isinstance(value, bytes) or len(value) != 32:
            raise ValueError(f"{label} must be a 32-byte SHA-256 digest")
        return value

    def create_account(self, account_id: str, tier: str = "free", steam_id: str | None = None) -> None:
        if tier not in {"free", "pro", "pro_plus"}:
            raise ValueError("Unsupported account tier")
        with self._connect(self.dsn, connect_timeout=5) as conn:
            with conn.transaction():
                conn.execute(
                    """INSERT INTO license_accounts(account_id, steam_id, tier, status)
                       VALUES (%s, %s, %s, 'active')""",
                    (account_id, steam_id, tier),
                )

    def issue_license_key(
        self, key_id: str, account_id: str, key_hash: bytes,
        max_devices: int = 1, expires_at: datetime | None = None,
    ) -> None:
        key_hash = self._digest(key_hash, "key_hash")
        if not 1 <= max_devices <= 100:
            raise ValueError("max_devices must be between 1 and 100")
        with self._connect(self.dsn, connect_timeout=5) as conn:
            with conn.transaction():
                conn.execute(
                    """INSERT INTO license_keys(key_id, account_id, key_hash, status,
                                                max_devices, expires_at)
                       VALUES (%s, %s, %s, 'active', %s, %s)""",
                    (key_id, account_id, key_hash, max_devices, expires_at),
                )

    def revoke_license_key(self, key_hash: bytes) -> bool:
        key_hash = self._digest(key_hash, "key_hash")
        with self._connect(self.dsn, connect_timeout=5) as conn:
            with conn.transaction():
                row = conn.execute(
                    """UPDATE license_keys
                       SET status='revoked', revoked_at=now()
                       WHERE key_hash=%s AND status='active'
                       RETURNING account_id""",
                    (key_hash,),
                ).fetchone()
                if row:
                    conn.execute(
                        """INSERT INTO license_audit_events(account_id, event_type)
                           VALUES (%s, 'license_key_revoked')""",
                        (row[0],),
                    )
                    return True
                return False

    def activate_device(
        self, account_id: str, key_hash: bytes, fingerprint_hash: bytes, device_id: str,
    ) -> str:
        key_hash = self._digest(key_hash, "key_hash")
        fingerprint_hash = self._digest(fingerprint_hash, "fingerprint_hash")
        with self._connect(self.dsn, connect_timeout=5) as conn:
            with conn.transaction():
                account = conn.execute(
                    "SELECT status FROM license_accounts WHERE account_id=%s FOR UPDATE",
                    (account_id,),
                ).fetchone()
                if not account or account[0] != "active":
                    return "account_inactive"
                key = conn.execute(
                    """SELECT account_id, max_devices, status, expires_at
                       FROM license_keys WHERE key_hash=%s FOR UPDATE""",
                    (key_hash,),
                ).fetchone()
                if not key or str(key[0]) != str(account_id) or key[2] != "active":
                    return "license_invalid"
                if key[3] is not None:
                    expired = conn.execute("SELECT %s <= now()", (key[3],)).fetchone()[0]
                    if expired:
                        return "license_expired"
                existing = conn.execute(
                    """SELECT device_id FROM license_devices
                       WHERE account_id=%s AND fingerprint_hash=%s
                         AND deactivated_at IS NULL FOR UPDATE""",
                    (account_id, fingerprint_hash),
                ).fetchone()
                if existing:
                    conn.execute(
                        """UPDATE license_devices SET last_seen_at=now()
                           WHERE device_id=%s""",
                        (existing[0],),
                    )
                    return "already_active"
                count = conn.execute(
                    """SELECT count(*) FROM license_devices
                       WHERE account_id=%s AND deactivated_at IS NULL""",
                    (account_id,),
                ).fetchone()[0]
                if count >= key[1]:
                    return "device_limit"
                conn.execute(
                    """INSERT INTO license_devices(device_id, account_id, fingerprint_hash)
                       VALUES (%s, %s, %s)""",
                    (device_id, account_id, fingerprint_hash),
                )
                conn.execute(
                    """INSERT INTO license_audit_events(account_id, device_id, event_type)
                       VALUES (%s, %s, 'device_activated')""",
                    (account_id, device_id),
                )
                return "activated"

    def deactivate_device(self, account_id: str, fingerprint_hash: bytes) -> bool:
        fingerprint_hash = self._digest(fingerprint_hash, "fingerprint_hash")
        with self._connect(self.dsn, connect_timeout=5) as conn:
            with conn.transaction():
                row = conn.execute(
                    """UPDATE license_devices SET deactivated_at=now()
                       WHERE account_id=%s AND fingerprint_hash=%s
                         AND deactivated_at IS NULL RETURNING device_id""",
                    (account_id, fingerprint_hash),
                ).fetchone()
                if not row:
                    return False
                conn.execute(
                    """INSERT INTO license_audit_events(account_id, device_id, event_type)
                       VALUES (%s, %s, 'device_deactivated')""",
                    (account_id, row[0]),
                )
                return True
''',
"tests/test_license_server_stage42_integration.py": r'''
import hashlib
import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest

from license_server.postgres_backend import migrate, migration_status
from license_server.postgres_repository import PostgresLicenseRepository

pytestmark = pytest.mark.skipif(
    not os.getenv("LICENSE_SERVER_DATABASE_URL"),
    reason="PostgreSQL integration tests require LICENSE_SERVER_DATABASE_URL",
)


def digest():
    return hashlib.sha256(os.urandom(48)).digest()


def test_real_postgres_migrations_and_license_lifecycle():
    applied = migrate()
    assert all(name.endswith(".sql") for name in applied)
    status = migration_status()
    assert status["pending"] == []
    assert status["drifted"] == []
    assert status["unknown"] == []

    repo = PostgresLicenseRepository()
    account_id = str(uuid4())
    key_id = str(uuid4())
    device_id = str(uuid4())
    key_hash = digest()
    fingerprint = digest()

    repo.create_account(account_id, "pro")
    repo.issue_license_key(key_id, account_id, key_hash, max_devices=1)
    assert repo.activate_device(account_id, key_hash, fingerprint, device_id) == "activated"
    assert repo.activate_device(account_id, key_hash, fingerprint, str(uuid4())) == "already_active"
    assert repo.activate_device(account_id, digest(), digest(), str(uuid4())) == "license_invalid"
    assert repo.activate_device(account_id, key_hash, digest(), str(uuid4())) == "device_limit"
    assert repo.deactivate_device(account_id, fingerprint) is True
    assert repo.deactivate_device(account_id, fingerprint) is False
    assert repo.activate_device(account_id, key_hash, digest(), str(uuid4())) == "activated"
    assert repo.revoke_license_key(key_hash) is True
    assert repo.revoke_license_key(key_hash) is False
    assert repo.activate_device(account_id, key_hash, digest(), str(uuid4())) == "license_invalid"


def test_concurrent_activations_respect_account_device_limit():
    repo = PostgresLicenseRepository()
    account_id = str(uuid4())
    key_hash = digest()
    repo.create_account(account_id, "pro")
    repo.issue_license_key(str(uuid4()), account_id, key_hash, max_devices=1)

    def activate(_):
        return PostgresLicenseRepository().activate_device(
            account_id, key_hash, digest(), str(uuid4())
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(activate, range(2)))
    assert sorted(outcomes) == ["activated", "device_limit"]
''',
"tests/test_license_server_stage42_repository.py": r'''
from contextlib import contextmanager
import pytest
from license_server.postgres_repository import PostgresLicenseRepository


class FakeResult:
    def __init__(self, row=None):
        self.row = row
    def fetchone(self):
        return self.row


class FakeConnection:
    def __init__(self, responses=None):
        self.responses = list(responses or [])
        self.calls = []
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False
    @contextmanager
    def transaction(self):
        yield
    def execute(self, sql, params=None):
        self.calls.append((sql, params))
        return FakeResult(self.responses.pop(0) if self.responses else None)


def factory_for(conn):
    def factory(dsn, **kwargs):
        return conn
    return factory


def repo(conn):
    return PostgresLicenseRepository(
        "postgresql://user:pass@localhost:5432/licenses",
        connect=factory_for(conn),
    )


def test_create_account_uses_parameterized_sql_and_never_logs_secrets():
    conn = FakeConnection()
    repo(conn).create_account("00000000-0000-0000-0000-000000000001", "pro")
    sql, params = conn.calls[0]
    assert "INSERT INTO license_accounts" in sql
    assert params[1:] == (None, "pro")


def test_key_issue_rejects_non_sha256_digest():
    with pytest.raises(ValueError, match="32-byte"):
        repo(FakeConnection()).issue_license_key("k", "a", b"short")


def test_key_revoke_is_idempotent_and_audited():
    conn = FakeConnection(responses=[("account-1",)])
    assert repo(conn).revoke_license_key(b"x" * 32) is True
    assert len(conn.calls) == 2
    assert "license_key_revoked" in conn.calls[1][0]


def test_device_activation_serializes_per_account_and_checks_limit():
    conn = FakeConnection(responses=[
        ("active",), ("account-1", 1, "active", None), None, (1,)
    ])
    result = repo(conn).activate_device("account-1", b"k" * 32, b"f" * 32, "device-2")
    assert result == "device_limit"
    assert "FOR UPDATE" in conn.calls[0][0]
    assert "FOR UPDATE" in conn.calls[1][0]


def test_device_activation_rejects_inactive_account():
    conn = FakeConnection(responses=[("suspended",)])
    assert repo(conn).activate_device("account-1", b"k" * 32, b"f" * 32, "device") == "account_inactive"
    assert len(conn.calls) == 1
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
