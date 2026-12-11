"""Stage 47: persistent account identities and opaque server sessions."""
from pathlib import Path
ROOT = Path(__file__).resolve().parent
module = r'''"""Account identity and opaque session persistence; no passwords or Steam secrets."""
from __future__ import annotations
import hashlib
import secrets
import sqlite3
from pathlib import Path

class AccountStore:
    def __init__(self, *, sqlite_path: str | None = None, database_url: str | None = None, connect=None):
        if bool(sqlite_path) == bool(database_url):
            raise ValueError("Choose exactly one account database backend")
        self.sqlite_path = str(sqlite_path) if sqlite_path else None
        self.database_url = database_url
        self._connect_pg = connect
        if database_url and connect is None:
            try:
                import psycopg
            except ImportError as exc:
                raise RuntimeError("Install license_server requirements for PostgreSQL") from exc
            self._connect_pg = lambda: psycopg.connect(database_url, connect_timeout=5)

    def initialize(self):
        if self.sqlite_path:
            Path(self.sqlite_path).parent.mkdir(parents=True, exist_ok=True)
            with sqlite3.connect(self.sqlite_path) as db:
                db.execute("""CREATE TABLE IF NOT EXISTS accounts (
                    account_id TEXT PRIMARY KEY, provider TEXT NOT NULL,
                    provider_subject TEXT NOT NULL, created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'active'
                    CHECK(status IN ('active','disabled')),
                    UNIQUE(provider,provider_subject))""")
                db.execute("""CREATE TABLE IF NOT EXISTS account_sessions (
                    session_hash CHAR(64) PRIMARY KEY,
                    account_id TEXT NOT NULL REFERENCES accounts(account_id) ON DELETE CASCADE,
                    created_at INTEGER NOT NULL, expires_at INTEGER NOT NULL,
                    last_seen_at INTEGER NOT NULL, revoked_at INTEGER)""")
                db.execute("CREATE INDEX IF NOT EXISTS account_sessions_account_idx ON account_sessions(account_id,expires_at)")
            return
        from .postgres_backend import migration_status
        status = migration_status(self.database_url)
        if status["pending"] or status["drifted"] or status["unknown"]:
            raise RuntimeError("PostgreSQL account schema is not ready; run migrations first")

    @staticmethod
    def _identity(provider: str, subject: str):
        if provider != "steam":
            raise ValueError("unsupported identity provider")
        if not isinstance(subject, str) or not subject.isascii() or not subject.isdigit() or not 5 <= len(subject) <= 20:
            raise ValueError("invalid provider subject")
        return f"steam:{subject}"

    def create_or_get(self, provider: str, subject: str, now: int) -> str:
        account_id = self._identity(provider, subject)
        if type(now) is not int or now < 0:
            raise ValueError("invalid account timestamp")
        if self.sqlite_path:
            with sqlite3.connect(self.sqlite_path, timeout=10) as db:
                db.execute("""INSERT INTO accounts(account_id,provider,provider_subject,created_at,updated_at)
                    VALUES(?,?,?,?,?) ON CONFLICT(provider,provider_subject)
                    DO UPDATE SET updated_at=excluded.updated_at""",
                    (account_id, provider, subject, now, now))
                row = db.execute("SELECT account_id,status FROM accounts WHERE provider=? AND provider_subject=?",
                                 (provider, subject)).fetchone()
        else:
            with self._connect_pg() as db:
                with db.transaction():
                    row = db.execute("""INSERT INTO accounts(account_id,provider,provider_subject,created_at,updated_at)
                        VALUES(%s,%s,%s,%s,%s) ON CONFLICT(provider,provider_subject)
                        DO UPDATE SET updated_at=EXCLUDED.updated_at RETURNING account_id,status""",
                        (account_id, provider, subject, now, now)).fetchone()
        if not row or row[1] != "active":
            raise PermissionError("account is disabled")
        return row[0]

    def create_session(self, account_id: str, now: int, ttl_seconds: int = 86400) -> str:
        if not isinstance(account_id, str) or not account_id or type(now) is not int or now < 0:
            raise ValueError("invalid session parameters")
        if type(ttl_seconds) is not int or not 300 <= ttl_seconds <= 30 * 86400:
            raise ValueError("session lifetime must be between 5 minutes and 30 days")
        token = secrets.token_urlsafe(32)
        digest = hashlib.sha256(token.encode("ascii")).hexdigest()
        if self.sqlite_path:
            with sqlite3.connect(self.sqlite_path, timeout=10) as db:
                db.execute("""INSERT INTO account_sessions(session_hash,account_id,created_at,expires_at,last_seen_at)
                    VALUES(?,?,?,?,?)""", (digest, account_id, now, now + ttl_seconds, now))
        else:
            with self._connect_pg() as db:
                with db.transaction():
                    db.execute("""INSERT INTO account_sessions(session_hash,account_id,created_at,expires_at,last_seen_at)
                        VALUES(%s,%s,%s,%s,%s)""", (digest, account_id, now, now + ttl_seconds, now))
        return token

    def get_session(self, token: str, now: int) -> str | None:
        if not isinstance(token, str) or not 20 <= len(token) <= 128 or type(now) is not int:
            return None
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        if self.sqlite_path:
            with sqlite3.connect(self.sqlite_path, timeout=10) as db:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute("""SELECT s.account_id,s.expires_at,s.revoked_at,a.status
                    FROM account_sessions s JOIN accounts a USING(account_id)
                    WHERE s.session_hash=?""", (digest,)).fetchone()
                if not row or row[2] is not None or row[1] <= now or row[3] != "active":
                    db.rollback()
                    return None
                db.execute("UPDATE account_sessions SET last_seen_at=? WHERE session_hash=?", (now, digest))
                db.commit()
                return row[0]
        with self._connect_pg() as db:
            with db.transaction():
                row = db.execute("""SELECT s.account_id,s.expires_at,s.revoked_at,a.status
                    FROM account_sessions s JOIN accounts a USING(account_id)
                    WHERE s.session_hash=%s FOR UPDATE OF s""", (digest,)).fetchone()
                if not row or row[2] is not None or row[1] <= now or row[3] != "active":
                    return None
                db.execute("UPDATE account_sessions SET last_seen_at=%s WHERE session_hash=%s", (now, digest))
                return row[0]

    def revoke_session(self, token: str, now: int) -> bool:
        if not isinstance(token, str) or not 20 <= len(token) <= 128 or type(now) is not int:
            return False
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        if self.sqlite_path:
            with sqlite3.connect(self.sqlite_path, timeout=10) as db:
                cur = db.execute("UPDATE account_sessions SET revoked_at=? WHERE session_hash=? AND revoked_at IS NULL",
                                 (now, digest))
                return cur.rowcount == 1
        with self._connect_pg() as db:
            with db.transaction():
                cur = db.execute("UPDATE account_sessions SET revoked_at=%s WHERE session_hash=%s AND revoked_at IS NULL",
                                 (now, digest))
                return cur.rowcount == 1

    def revoke_all(self, account_id: str, now: int) -> int:
        if not isinstance(account_id, str) or not account_id or type(now) is not int:
            raise ValueError("invalid account or timestamp")
        if self.sqlite_path:
            with sqlite3.connect(self.sqlite_path, timeout=10) as db:
                cur = db.execute("UPDATE account_sessions SET revoked_at=? WHERE account_id=? AND revoked_at IS NULL",
                                 (now, account_id))
                return cur.rowcount
        with self._connect_pg() as db:
            with db.transaction():
                cur = db.execute("UPDATE account_sessions SET revoked_at=%s WHERE account_id=%s AND revoked_at IS NULL",
                                 (now, account_id))
                return cur.rowcount
'''
p = ROOT / "license_server" / "accounts.py"
p.parent.mkdir(parents=True, exist_ok=True)
p.write_text(module, encoding="utf-8")
migration = ROOT / "license_server" / "migrations" / "0012_accounts_and_sessions.sql"
if not migration.exists():
    migration.write_text("""CREATE TABLE accounts (
    account_id TEXT PRIMARY KEY,
    provider TEXT NOT NULL CHECK (provider IN ('steam')),
    provider_subject TEXT NOT NULL,
    created_at BIGINT NOT NULL,
    updated_at BIGINT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','disabled')),
    UNIQUE(provider, provider_subject)
);
CREATE TABLE account_sessions (
    session_hash CHAR(64) PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES accounts(account_id) ON DELETE CASCADE,
    created_at BIGINT NOT NULL,
    expires_at BIGINT NOT NULL CHECK (expires_at > created_at),
    last_seen_at BIGINT NOT NULL,
    revoked_at BIGINT
);
CREATE INDEX account_sessions_account_idx ON account_sessions(account_id, expires_at);
""", encoding="utf-8")
print("Stage 47 account and session store generated.")
