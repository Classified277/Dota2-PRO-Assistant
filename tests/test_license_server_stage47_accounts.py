import os
import sqlite3
import pytest
from license_server.accounts import AccountStore

def test_steam_identity_is_stable_and_idempotent(tmp_path):
    store = AccountStore(sqlite_path=str(tmp_path / "accounts.sqlite3"))
    store.initialize()
    first = store.create_or_get("steam", "76561198000000000", 100)
    second = store.create_or_get("steam", "76561198000000000", 200)
    assert first == second == "steam:76561198000000000"

def test_identity_rejects_non_steam_and_malformed_subject(tmp_path):
    store = AccountStore(sqlite_path=str(tmp_path / "accounts.sqlite3"))
    store.initialize()
    for provider, subject in (("password", "76561198000000000"),
                              ("steam", "abc123"), ("steam", "1234"),
                              ("steam", "７６５６１１９８００００００００")):
        with pytest.raises(ValueError):
            store.create_or_get(provider, subject, 100)

def test_sessions_store_only_hash_and_expire_at_exact_boundary(tmp_path):
    path = tmp_path / "accounts.sqlite3"
    store = AccountStore(sqlite_path=str(path))
    store.initialize()
    account = store.create_or_get("steam", "76561198000000000", 100)
    token = store.create_session(account, 100, ttl_seconds=600)
    assert store.get_session(token, 699) == account
    assert store.get_session(token, 700) is None
    digest = __import__("hashlib").sha256(token.encode("ascii")).hexdigest()
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT 1 FROM account_sessions WHERE session_hash=?", (digest,)).fetchone()
        assert db.execute("SELECT 1 FROM account_sessions WHERE session_hash=?", (token,)).fetchone() is None

def test_session_revocation_and_revoke_all(tmp_path):
    store = AccountStore(sqlite_path=str(tmp_path / "accounts.sqlite3"))
    store.initialize()
    account = store.create_or_get("steam", "76561198000000000", 100)
    first = store.create_session(account, 100)
    second = store.create_session(account, 100)
    assert store.revoke_session(first, 110)
    assert store.get_session(first, 111) is None
    assert store.revoke_all(account, 120) == 1
    assert store.get_session(second, 121) is None

def test_session_lifetime_is_bounded(tmp_path):
    store = AccountStore(sqlite_path=str(tmp_path / "accounts.sqlite3"))
    store.initialize()
    account = store.create_or_get("steam", "76561198000000000", 100)
    for ttl in (299, 30 * 86400 + 1):
        with pytest.raises(ValueError):
            store.create_session(account, 100, ttl)

@pytest.mark.skipif(not os.environ.get("LICENSE_SERVER_DATABASE_URL"), reason="PostgreSQL integration only")
def test_postgres_account_and_session_persistence():
    url = os.environ["LICENSE_SERVER_DATABASE_URL"]
    store = AccountStore(database_url=url)
    account = store.create_or_get("steam", "76561198000000001", 1000)
    token = store.create_session(account, 1000, ttl_seconds=600)
    try:
        assert store.get_session(token, 1599) == account
        assert store.revoke_session(token, 1600)
        assert store.get_session(token, 1601) is None
    finally:
        store.revoke_all(account, 1700)
