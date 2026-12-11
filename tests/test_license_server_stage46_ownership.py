import os
import sqlite3
import pytest
from license_server.subscription_store import SubscriptionStore
from license_server.subscriptions import SubscriptionStatus
from license_server.postgres_store import PostgresLicenseStore

def make_sqlite_store(tmp_path):
    store = SubscriptionStore(sqlite_path=str(tmp_path / "ownership.sqlite3"))
    store.initialize()
    with sqlite3.connect(store.sqlite_path) as db:
        db.execute("CREATE TABLE runtime_licenses (license_id TEXT PRIMARY KEY, tier TEXT, status TEXT, expires_at INTEGER, revoked_at INTEGER)")
        db.executemany("INSERT INTO runtime_licenses VALUES (?, 'pro', 'active', 10000, NULL)",
                       [("lic-one",), ("lic-two",)])
    return store

def test_one_license_cannot_be_linked_to_two_accounts(tmp_path):
    store = make_sqlite_store(tmp_path)
    first, _ = store.apply_provider_event(
        event_id="own-evt-1", raw_payload=b"one", account_id="acct-one",
        event_type="payment.succeeded", now=100, tier="pro",
        period_seconds=500, license_id="lic-one")
    assert first
    with pytest.raises(sqlite3.IntegrityError):
        store.apply_provider_event(
            event_id="own-evt-2", raw_payload=b"two", account_id="acct-two",
            event_type="payment.succeeded", now=200, tier="pro_plus",
            period_seconds=900, license_id="lic-one")
    assert store.get("acct-two") is None
    with sqlite3.connect(store.sqlite_path) as db:
        assert db.execute("SELECT expires_at FROM runtime_licenses WHERE license_id='lic-one'").fetchone()[0] == 600

def test_existing_account_cannot_swap_its_license(tmp_path):
    store = make_sqlite_store(tmp_path)
    store.apply_provider_event(
        event_id="swap-evt-1", raw_payload=b"one", account_id="acct-one",
        event_type="payment.succeeded", now=100, tier="pro",
        period_seconds=500, license_id="lic-one")
    with pytest.raises(ValueError, match="immutable"):
        store.apply_provider_event(
            event_id="swap-evt-2", raw_payload=b"two", account_id="acct-one",
            event_type="payment.succeeded", now=200, tier="pro_plus",
            period_seconds=900, license_id="lic-two")
    assert store.get("acct-one").license_id == "lic-one"

def test_account_identifier_rejects_whitespace_and_controls(tmp_path):
    store = make_sqlite_store(tmp_path)
    for account_id in ("bad account", "bad\naccount", "bad\taccount"):
        with pytest.raises(ValueError, match="account"):
            store.apply_provider_event(
                event_id="invalid-" + str(len(account_id)), raw_payload=b"x",
                account_id=account_id, event_type="payment.succeeded",
                now=100, tier="pro", period_seconds=100, license_id="lic-one")

@pytest.mark.skipif(not os.environ.get("LICENSE_SERVER_DATABASE_URL"), reason="PostgreSQL integration only")
def test_postgres_unique_index_rejects_duplicate_license_owner():
    url = os.environ["LICENSE_SERVER_DATABASE_URL"]
    license_store = PostgresLicenseStore(url, b"p" * 32)
    store = SubscriptionStore(database_url=url)
    one = license_store.create_license(tier="pro", expires_at=5000, now=1000)
    account_a = "stage46-a-" + one["license_id"]
    account_b = "stage46-b-" + one["license_id"]
    try:
        store.apply_provider_event(event_id="stage46-one-" + one["license_id"],
            raw_payload=b"one", account_id=account_a, event_type="payment.succeeded",
            now=1100, tier="pro", period_seconds=1000, license_id=one["license_id"])
        with pytest.raises(Exception):
            store.apply_provider_event(event_id="stage46-two-" + one["license_id"],
                raw_payload=b"two", account_id=account_b, event_type="payment.succeeded",
                now=1200, tier="pro_plus", period_seconds=1000, license_id=one["license_id"])
        assert store.get(account_b) is None
    finally:
        license_store.revoke_license(one["license_id"], 1300)
