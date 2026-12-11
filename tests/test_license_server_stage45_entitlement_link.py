import os
import sqlite3
import pytest
from license_server.subscription_store import SubscriptionStore
from license_server.postgres_store import PostgresLicenseStore
from license_server.subscriptions import Subscription, SubscriptionStatus

def test_sqlite_subscription_persists_license_link(tmp_path):
    store = SubscriptionStore(sqlite_path=str(tmp_path / "sub.sqlite3"))
    store.initialize()
    sub = Subscription("pro", SubscriptionStatus.ACTIVE, 500, "sub-1", "lic-1")
    store.save("acct-1", sub, 100)
    assert store.get("acct-1") == sub

def test_sqlite_webhook_updates_runtime_license_atomically(tmp_path):
    store = SubscriptionStore(sqlite_path=str(tmp_path / "sub.sqlite3"))
    store.initialize()
    with sqlite3.connect(store.sqlite_path) as db:
        db.execute("CREATE TABLE runtime_licenses (license_id TEXT PRIMARY KEY, tier TEXT, status TEXT, expires_at INTEGER, revoked_at INTEGER)")
        db.execute("INSERT INTO runtime_licenses VALUES ('lic-1','pro','active',200,NULL)")
    applied, sub = store.apply_provider_event(
        event_id="evt-1", raw_payload=b'{"id":"evt-1"}', account_id="acct-1",
        event_type="payment.succeeded", now=100, tier="pro_plus",
        period_seconds=300, license_id="lic-1")
    assert applied and sub.license_id == "lic-1" and sub.expires_at == 400
    with sqlite3.connect(store.sqlite_path) as db:
        assert db.execute("SELECT tier,expires_at FROM runtime_licenses WHERE license_id='lic-1'").fetchone() == ("pro_plus", 400)
    replay, _ = store.apply_provider_event(
        event_id="evt-1", raw_payload=b'{"id":"evt-1"}', account_id="acct-1",
        event_type="payment.succeeded", now=101, tier="pro_plus",
        period_seconds=300, license_id="lic-1")
    assert replay is False

def test_sqlite_webhook_fails_closed_without_runtime_license_table(tmp_path):
    store = SubscriptionStore(sqlite_path=str(tmp_path / "sub.sqlite3"))
    store.initialize()
    with pytest.raises(RuntimeError, match="runtime_licenses"):
        store.apply_provider_event(
            event_id="evt-2", raw_payload=b'{}', account_id="acct-2",
            event_type="payment.succeeded", now=100, tier="pro",
            period_seconds=100, license_id="missing")

@pytest.mark.skipif(not os.environ.get('LICENSE_SERVER_DATABASE_URL'), reason='PostgreSQL integration runs in the dedicated CI job')
def test_postgres_webhook_updates_real_runtime_license_and_revokes_it():
    url = os.environ["LICENSE_SERVER_DATABASE_URL"]
    licenses = PostgresLicenseStore(url, b"p" * 32)
    store = SubscriptionStore(database_url=url)
    store.initialize()
    created = licenses.create_license(tier="pro", expires_at=5000, max_devices=1,
                                      notes="stage45 integration test", now=1000)
    license_id = created["license_id"]
    try:
        applied, sub = store.apply_provider_event(
            event_id="stage45-pay-" + license_id, raw_payload=b'{"id":"stage45-pay"}',
            account_id="stage45-account-" + license_id, event_type="payment.succeeded",
            now=1100, tier="pro_plus", period_seconds=3600, license_id=license_id)
        assert applied and sub.license_id == license_id and sub.expires_at == 4700
        current = licenses.get_license(license_id)
        assert current["tier"] == "pro_plus" and current["expires_at"] == 4700
        revoked, sub = store.apply_provider_event(
            event_id="stage45-revoke-" + license_id, raw_payload=b'{"id":"stage45-revoke"}',
            account_id="stage45-account-" + license_id, event_type="payment.refunded",
            now=1200)
        assert revoked and sub.status == SubscriptionStatus.REVOKED
        assert licenses.get_license(license_id)["status"] == "revoked"
    finally:
        licenses.revoke_license(license_id, 1300)
