"""Stage 42: add a guarded, repeatable SQLite-to-PostgreSQL import utility."""
from pathlib import Path
import textwrap

ROOT = Path(__file__).resolve().parent
FILES = {
"license_server/sqlite_import.py": r'''
"""Explicit, transactional import from the legacy SQLite LicenseStore database."""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from pathlib import Path

from .postgres_backend import migration_status, validate_database_url

TABLES = (
    ("licenses", ("license_id", "key_hash", "tier", "status", "expires_at",
                  "max_devices", "created_at", "revoked_at", "notes"),
     ("license_id",)),
    ("license_devices", ("license_id", "device_id", "activated_at",
                         "last_seen_at", "deactivated_at"),
     ("license_id", "device_id")),
    ("activation_limits", ("fingerprint", "window_start", "request_count"),
     ("fingerprint", "window_start")),
    ("license_audit", ("audit_id", "occurred_at", "action", "license_id",
                       "device_fingerprint", "outcome"),
     ("audit_id",)),
)

TARGETS = {
    "licenses": ("runtime_licenses",),
    "license_devices": ("runtime_license_devices",),
    "activation_limits": ("runtime_activation_limits",),
    "license_audit": ("runtime_license_audit",),
}


class SQLiteImportError(RuntimeError):
    pass


def _open_source(path: str | Path):
    source = Path(path).expanduser().resolve()
    if not source.is_file():
        raise SQLiteImportError("SQLite source database file does not exist")
    conn = sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    conn.execute("BEGIN")
    check = conn.execute("PRAGMA quick_check").fetchone()
    if not check or check[0] != "ok":
        conn.close()
        raise SQLiteImportError("SQLite integrity check failed")
    for table, columns, _ in TABLES:
        found = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        missing = set(columns) - found
        if missing:
            conn.close()
            raise SQLiteImportError(
                f"SQLite schema mismatch in {table}; missing columns: {', '.join(sorted(missing))}"
            )
    return conn


def _read_batches(conn, table: str, columns: tuple[str, ...], order: tuple[str, ...],
                  batch_size: int = 500):
    names = ", ".join(f'"{name}"' for name in columns)
    ordering = ", ".join(f'"{name}"' for name in order)
    cursor = conn.execute(f'SELECT {names} FROM "{table}" ORDER BY {ordering}')
    while True:
        rows = cursor.fetchmany(batch_size)
        if not rows:
            break
        yield [tuple(row) for row in rows]


def _snapshot_digest(conn):
    digest = hashlib.sha256()
    counts = {}
    for table, columns, order in TABLES:
        count = 0
        for batch in _read_batches(conn, table, columns, order):
            for row in batch:
                payload = json.dumps(
                    [table, *row], ensure_ascii=False, separators=(",", ":"), default=str
                ).encode("utf-8")
                digest.update(len(payload).to_bytes(8, "big"))
                digest.update(payload)
                count += 1
        counts[table] = count
    return digest.hexdigest(), counts


def _validate_rows(conn):
    for batch in _read_batches(
        conn, "licenses", TABLES[0][1], TABLES[0][2]
    ):
        for row in batch:
            key_hash = row[1]
            if not isinstance(key_hash, str) or len(key_hash) != 64:
                raise SQLiteImportError("SQLite contains a malformed license-key digest")
            try:
                bytes.fromhex(key_hash)
            except ValueError as exc:
                raise SQLiteImportError("SQLite contains a malformed license-key digest") from exc
    for table, columns, order in TABLES[1:]:
        for batch in _read_batches(conn, table, columns, order):
            if table == "license_audit":
                continue
            for row in batch:
                digest = row[0] if table == "activation_limits" else None
                if digest is not None:
                    if not isinstance(digest, str) or len(digest) != 64:
                        raise SQLiteImportError("SQLite contains a malformed rate-limit fingerprint")
                    try:
                        bytes.fromhex(digest)
                    except ValueError as exc:
                        raise SQLiteImportError("SQLite contains a malformed rate-limit fingerprint") from exc


def import_sqlite_database(sqlite_path: str | Path, database_url: str | None = None,
                           *, connect=None) -> dict:
    dsn = validate_database_url(database_url)
    status = migration_status(dsn, connect=connect)
    if status["pending"] or status["drifted"] or status["unknown"]:
        raise SQLiteImportError("PostgreSQL migrations are not current; run the migration command first")
    source = _open_source(sqlite_path)
    try:
        _validate_rows(source)
        source_hash, counts = _snapshot_digest(source)
        connector = connect
        if connector is None:
            try:
                import psycopg
            except ImportError as exc:
                raise RuntimeError("Install license_server requirements to use PostgreSQL") from exc
            connector = psycopg.connect
        with connector(dsn, connect_timeout=5) as pg:
            with pg.transaction():
                existing = pg.execute(
                    "SELECT license_count, device_count, rate_limit_count, audit_count "
                    "FROM runtime_sqlite_imports WHERE source_sha256=%s",
                    (source_hash,),
                ).fetchone()
                expected = (
                    counts["licenses"], counts["license_devices"],
                    counts["activation_limits"], counts["license_audit"],
                )
                if existing:
                    actual = tuple(existing)
                    if actual != expected:
                        raise SQLiteImportError("Import ledger counts do not match the SQLite snapshot")
                    return {"source_sha256": source_hash, "counts": counts, "already_imported": True}

                occupied = pg.execute(
                    """SELECT
                       (SELECT count(*) FROM runtime_licenses),
                       (SELECT count(*) FROM runtime_license_devices),
                       (SELECT count(*) FROM runtime_activation_limits),
                       (SELECT count(*) FROM runtime_license_audit)"""
                ).fetchone()
                if any(int(value) for value in occupied):
                    raise SQLiteImportError(
                        "PostgreSQL runtime tables are not empty; refusing an implicit merge"
                    )

                statements = {
                    "licenses": (
                        "INSERT INTO runtime_licenses "
                        "(license_id,key_hash,tier,status,expires_at,max_devices,created_at,revoked_at,notes) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                        TABLES[0][1], TABLES[0][2]),
                    "license_devices": (
                        "INSERT INTO runtime_license_devices "
                        "(license_id,device_id,activated_at,last_seen_at,deactivated_at) "
                        "VALUES (%s,%s,%s,%s,%s)",
                        TABLES[1][1], TABLES[1][2]),
                    "activation_limits": (
                        "INSERT INTO runtime_activation_limits "
                        "(fingerprint,window_start,request_count) VALUES (%s,%s,%s)",
                        TABLES[2][1], TABLES[2][2]),
                    "license_audit": (
                        "INSERT INTO runtime_license_audit "
                        "(audit_id,occurred_at,action,license_id,device_fingerprint,outcome) "
                        "OVERRIDING SYSTEM VALUE VALUES (%s,%s,%s,%s,%s,%s)",
                        TABLES[3][1], TABLES[3][2]),
                }
                for table, _, _ in TABLES:
                    sql, columns, order = statements[table]
                    for batch in _read_batches(source, table, columns, order):
                        with pg.cursor() as cursor:
                            cursor.executemany(sql, batch)

                pg.execute(
                    """SELECT setval(
                       pg_get_serial_sequence('runtime_license_audit','audit_id'),
                       COALESCE(MAX(audit_id), 1),
                       MAX(audit_id) IS NOT NULL
                       ) FROM runtime_license_audit"""
                )
                pg.execute(
                    """INSERT INTO runtime_sqlite_imports
                       (source_sha256,license_count,device_count,rate_limit_count,audit_count)
                       VALUES (%s,%s,%s,%s,%s)""",
                    (source_hash, *expected),
                )
        return {"source_sha256": source_hash, "counts": counts, "already_imported": False}
    finally:
        source.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Import a legacy SQLite license database into PostgreSQL")
    parser.add_argument("sqlite_path", help="Path to the existing SQLite license database")
    args = parser.parse_args()
    result = import_sqlite_database(args.sqlite_path)
    print({
        "already_imported": result["already_imported"],
        "counts": result["counts"],
        "source_sha256": result["source_sha256"],
    })
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
''',
"tests/test_license_server_stage42_sqlite_import.py": r'''
import os
import sqlite3

import pytest

from license_server.postgres_backend import migrate
from license_server.sqlite_import import SQLiteImportError, import_sqlite_database

pytestmark = pytest.mark.skipif(
    not os.getenv("LICENSE_SERVER_DATABASE_URL"),
    reason="Live SQLite import tests require PostgreSQL",
)


def make_source(path):
    conn = sqlite3.connect(path)
    conn.executescript("""
    CREATE TABLE licenses (
        license_id TEXT PRIMARY KEY, key_hash TEXT NOT NULL UNIQUE,
        tier TEXT NOT NULL, status TEXT NOT NULL, expires_at INTEGER NOT NULL,
        max_devices INTEGER NOT NULL, created_at INTEGER NOT NULL,
        revoked_at INTEGER, notes TEXT NOT NULL DEFAULT ''
    );
    CREATE TABLE license_devices (
        license_id TEXT NOT NULL, device_id TEXT NOT NULL,
        activated_at INTEGER NOT NULL, last_seen_at INTEGER NOT NULL,
        deactivated_at INTEGER, PRIMARY KEY (license_id, device_id)
    );
    CREATE TABLE activation_limits (
        fingerprint TEXT NOT NULL, window_start INTEGER NOT NULL,
        request_count INTEGER NOT NULL, PRIMARY KEY (fingerprint, window_start)
    );
    CREATE TABLE license_audit (
        audit_id INTEGER PRIMARY KEY AUTOINCREMENT, occurred_at INTEGER NOT NULL,
        action TEXT NOT NULL, license_id TEXT, device_fingerprint TEXT, outcome TEXT NOT NULL
    );
    """)
    conn.execute(
        "INSERT INTO licenses VALUES(?,?,?,?,?,?,?,?,?)",
        ("legacy-license-1", "a" * 64, "pro_plus", "active", 2_100_000_000, 2, 1_900_000_000, None, "legacy"),
    )
    conn.execute(
        "INSERT INTO license_devices VALUES(?,?,?,?,?)",
        ("legacy-license-1", "device-legacy-0001", 1_900_000_001, 1_900_000_002, None),
    )
    conn.execute(
        "INSERT INTO activation_limits VALUES(?,?,?)",
        ("b" * 64, 1_900_000_000, 3),
    )
    conn.execute(
        "INSERT INTO license_audit(audit_id,occurred_at,action,license_id,device_fingerprint,outcome) "
        "VALUES(?,?,?,?,?,?)",
        (41, 1_900_000_003, "license_created", "legacy-license-1", None, "success"),
    )
    conn.commit()
    conn.close()


def reset_postgres():
    import psycopg
    from license_server.postgres_backend import validate_database_url
    with psycopg.connect(validate_database_url()) as conn:
        conn.execute(
            "TRUNCATE runtime_license_audit, runtime_activation_limits, "
            "runtime_license_devices, runtime_licenses, runtime_sqlite_imports "
            "RESTART IDENTITY CASCADE"
        )


def test_import_is_atomic_preserves_legacy_rows_and_is_idempotent(tmp_path):
    migrate()
    reset_postgres()
    source = tmp_path / "legacy.sqlite3"
    make_source(source)
    first = import_sqlite_database(source)
    assert first["already_imported"] is False
    assert first["counts"] == {
        "licenses": 1, "license_devices": 1,
        "activation_limits": 1, "license_audit": 1,
    }
    second = import_sqlite_database(source)
    assert second["already_imported"] is True
    assert second["source_sha256"] == first["source_sha256"]

    import psycopg
    from license_server.postgres_backend import validate_database_url
    with psycopg.connect(validate_database_url()) as conn:
        license_row = conn.execute(
            "SELECT license_id,key_hash,tier,status,expires_at,max_devices,created_at,revoked_at,notes "
            "FROM runtime_licenses WHERE license_id=%s",
            ("legacy-license-1",),
        ).fetchone()
        device_row = conn.execute(
            "SELECT license_id,device_id,activated_at,last_seen_at,deactivated_at "
            "FROM runtime_license_devices WHERE license_id=%s",
            ("legacy-license-1",),
        ).fetchone()
        limit_row = conn.execute(
            "SELECT fingerprint,window_start,request_count FROM runtime_activation_limits"
        ).fetchone()
        audit_row = conn.execute(
            "SELECT audit_id,occurred_at,action,license_id,device_fingerprint,outcome "
            "FROM runtime_license_audit WHERE audit_id=41"
        ).fetchone()
    assert tuple(license_row) == (
        "legacy-license-1", "a" * 64, "pro_plus", "active",
        2_100_000_000, 2, 1_900_000_000, None, "legacy",
    )
    assert tuple(device_row) == (
        "legacy-license-1", "device-legacy-0001",
        1_900_000_001, 1_900_000_002, None,
    )
    assert tuple(limit_row) == ("b" * 64, 1_900_000_000, 3)
    assert tuple(audit_row) == (
        41, 1_900_000_003, "license_created", "legacy-license-1", None, "success",
    )


def test_import_rejects_merge_into_nonempty_postgres(tmp_path):
    migrate()
    reset_postgres()
    source = tmp_path / "legacy.sqlite3"
    make_source(source)
    from license_server.postgres_backend import validate_database_url
    import psycopg
    dsn = validate_database_url()
    # Seed one PostgreSQL row through the same store table contract.
    with psycopg.connect(dsn) as conn:
        conn.execute(
            "INSERT INTO runtime_licenses "
            "(license_id,key_hash,tier,status,expires_at,max_devices,created_at,notes) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            ("occupied", "c" * 64, "pro", "active", 2_100_000_000, 1, 1_900_000_000, ""),
        )
    with pytest.raises(SQLiteImportError, match="not empty"):
        import_sqlite_database(source)
''',
}

doc = ROOT / "POSTGRES_MIGRATIONS_STAGE42_RU.md"
if doc.is_file():
    current = doc.read_text(encoding="utf-8")
    section = "\n\n## Перенос существующей SQLite-базы\n\nПеренос выполняется вручную и только после остановки License API и создания отдельной резервной копии SQLite-файла. Сначала примените миграции PostgreSQL, затем выполните:\n\n    python -m license_server.sqlite_import ./license_server_data/licenses.sqlite3\n\nЕсли сервер использует нестандартный путь, укажите фактический файл из LICENSE_DATABASE_PATH.\n\nИмпорт открывает SQLite только для чтения, проверяет целостность и обязательные таблицы, переносит хеши ключей, устройства, лимиты и аудит одной транзакцией. **Обязательно сохраните прежнее значение LICENSE_KEY_PEPPER без изменений**: хеши ключей и отпечатки устройств вычислены с ним; при другом pepper уже выданные ключи не будут распознаваться. Перед импортом сохраните резервную копию SQLite и проверьте совпадение конфигурации pepper в защищённом хранилище секретов. Секретные исходные ключи в SQLite не хранятся и не экспортируются. Повторный импорт того же снимка распознаётся по SHA-256. Если целевые таблицы PostgreSQL уже содержат данные, импорт откажется выполнять неявное объединение. Для нового снимка или слияния сначала требуется отдельный проверенный план миграции.\n"
    if "## Перенос существующей SQLite-базы" not in current:
        doc.write_text(current.rstrip() + section, encoding="utf-8")

for rel, content in FILES.items():
    target = ROOT / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    normalized = textwrap.dedent(content).lstrip()
    if target.exists():
        if target.read_text(encoding="utf-8") == normalized:
            continue
        raise SystemExit(f"Stage 42 SQLite import target already exists with different content: {rel}")
    target.write_text(normalized, encoding="utf-8")

print("Stage 42 guarded SQLite import utility and PostgreSQL integration tests added.")
