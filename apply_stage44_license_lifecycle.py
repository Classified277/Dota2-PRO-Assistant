"""Stage 44: deterministic subscription lifecycle domain and tests."""
from pathlib import Path
ROOT = Path(__file__).resolve().parent
files = {
"license_server/subscriptions.py": r'''
"""Deterministic subscription lifecycle rules; payment confirmation is always external."""
from __future__ import annotations
from dataclasses import dataclass
from enum import Enum

class SubscriptionStatus(str, Enum):
    ACTIVE = "active"
    CANCEL_AT_PERIOD_END = "cancel_at_period_end"
    EXPIRED = "expired"
    REVOKED = "revoked"

@dataclass(frozen=True)
class Subscription:
    tier: str
    status: SubscriptionStatus
    expires_at: int
    subscription_id: str = ""

    def __post_init__(self):
        if self.tier not in {"pro", "pro_plus"}:
            raise ValueError("tier must be pro or pro_plus")
        if self.expires_at < 0:
            raise ValueError("expires_at must be a non-negative Unix timestamp")

def effective_status(subscription: Subscription, now: int) -> SubscriptionStatus:
    if subscription.status == SubscriptionStatus.REVOKED:
        return SubscriptionStatus.REVOKED
    if now >= subscription.expires_at:
        return SubscriptionStatus.EXPIRED
    return subscription.status

def feature_tier(subscription: Subscription | None, now: int) -> str:
    """Fail closed to free; never delete local user data."""
    if subscription is None:
        return "free"
    if effective_status(subscription, now) in {SubscriptionStatus.EXPIRED, SubscriptionStatus.REVOKED}:
        return "free"
    return subscription.tier

def notifications_due(subscription: Subscription, now: int, sent: set[int] | None = None) -> tuple[int, ...]:
    """Return unsent reminder offsets (7d, 3d, 0) once threshold reached."""
    sent = sent or set()
    remaining = subscription.expires_at - now
    thresholds = (7 * 86400, 3 * 86400)
    due = [day for day in thresholds if day not in sent and 0 < remaining <= day]
    if remaining <= 0 and 0 not in sent:
        due.append(0)
    return tuple(due)

def cancel_at_period_end(subscription: Subscription, now: int | None = None) -> Subscription:
    if subscription.status == SubscriptionStatus.REVOKED:
        return subscription
    if now is not None and now >= subscription.expires_at:
        return Subscription(subscription.tier, SubscriptionStatus.EXPIRED,
                            subscription.expires_at, subscription.subscription_id)
    if subscription.status == SubscriptionStatus.EXPIRED:
        return subscription
    return Subscription(subscription.tier, SubscriptionStatus.CANCEL_AT_PERIOD_END,
                        subscription.expires_at, subscription.subscription_id)

def revoke_subscription(subscription: Subscription) -> Subscription:
    """Immediate entitlement removal for a verified refund/chargeback/revocation."""
    return Subscription(subscription.tier, SubscriptionStatus.REVOKED,
                        subscription.expires_at, subscription.subscription_id)

def apply_confirmed_renewal(subscription: Subscription | None, *, tier: str,
                            period_seconds: int, now: int, payment_confirmed: bool,
                            payment_event_id: str, processed_event_ids: set[str] | None = None
                            ) -> tuple[Subscription, set[str]]:
    """Extend only after trusted payment confirmation; event IDs make retries idempotent."""
    if not payment_confirmed:
        raise PermissionError("renewal requires confirmed payment")
    if tier not in {"pro", "pro_plus"} or period_seconds <= 0 or not payment_event_id:
        raise ValueError("invalid renewal parameters")
    processed = set(processed_event_ids or ())
    if payment_event_id in processed:
        if subscription is None:
            raise ValueError("cannot replay renewal without its subscription record")
        return subscription, processed
    base = max(now, subscription.expires_at) if subscription else now
    renewed = Subscription(tier, SubscriptionStatus.ACTIVE, base + period_seconds,
                           subscription.subscription_id if subscription else "")
    processed.add(payment_event_id)
    return renewed, processed
''',
"tests/test_license_server_stage44_subscriptions.py": r'''
import pytest
from license_server.subscriptions import (
    Subscription, SubscriptionStatus, effective_status, feature_tier,
    notifications_due, cancel_at_period_end, apply_confirmed_renewal,
)
DAY = 86400

def test_expiry_falls_back_to_free_without_touching_subscription_data():
    sub = Subscription("pro_plus", SubscriptionStatus.ACTIVE, 1000)
    assert feature_tier(sub, 999) == "pro_plus"
    assert feature_tier(sub, 1000) == "free"
    assert sub.tier == "pro_plus" and sub.expires_at == 1000
    from license_server.subscriptions import revoke_subscription
    assert feature_tier(revoke_subscription(sub), 999) == "free"

def test_reminders_are_threshold_based_and_deduplicated_by_caller_state():
    sub = Subscription("pro", SubscriptionStatus.ACTIVE, 10 * DAY)
    assert notifications_due(sub, 7 * DAY) == (7 * DAY, 3 * DAY)
    assert notifications_due(sub, 7 * DAY, {7 * DAY}) == (3 * DAY,)
    assert notifications_due(sub, 10 * DAY) == (0,)
    assert notifications_due(sub, 10 * DAY, {0}) == ()

def test_cancel_keeps_paid_access_until_expiry():
    sub = Subscription("pro", SubscriptionStatus.ACTIVE, 100)
    cancelled = cancel_at_period_end(sub)
    assert cancelled.status == SubscriptionStatus.CANCEL_AT_PERIOD_END
    assert feature_tier(cancelled, 99) == "pro"
    assert feature_tier(cancelled, 100) == "free"

def test_renewal_requires_payment_confirmation_and_is_idempotent():
    sub = Subscription("pro", SubscriptionStatus.ACTIVE, 200)
    with pytest.raises(PermissionError):
        apply_confirmed_renewal(sub, tier="pro", period_seconds=100, now=150,
                                payment_confirmed=False, payment_event_id="evt-1")
    renewed, events = apply_confirmed_renewal(
        sub, tier="pro_plus", period_seconds=100, now=150,
        payment_confirmed=True, payment_event_id="evt-1")
    assert renewed.tier == "pro_plus" and renewed.expires_at == 300
    replay, same_events = apply_confirmed_renewal(
        renewed, tier="pro_plus", period_seconds=100, now=250,
        payment_confirmed=True, payment_event_id="evt-1", processed_event_ids=events)
    assert replay == renewed and same_events == events

def test_renewal_after_expiry_starts_from_current_time():
    sub = Subscription("pro", SubscriptionStatus.ACTIVE, 100)
    renewed, _ = apply_confirmed_renewal(sub, tier="pro", period_seconds=50, now=150,
                                         payment_confirmed=True, payment_event_id="evt-2")
    assert renewed.expires_at == 200 and effective_status(renewed, 150) == SubscriptionStatus.ACTIVE
''',

"license_server/subscription_store.py": r'''
"""Persistent subscription records and idempotency ledger (SQLite/PostgreSQL)."""
from __future__ import annotations
import hashlib
import json
import sqlite3
from pathlib import Path
from .subscriptions import Subscription, SubscriptionStatus

class SubscriptionStore:
    def __init__(self, *, sqlite_path: str | None = None, database_url: str | None = None, connect=None):
        if bool(sqlite_path) == bool(database_url):
            raise ValueError("Choose exactly one subscription database backend")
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
                db.execute("""CREATE TABLE IF NOT EXISTS subscriptions (
                    account_id TEXT PRIMARY KEY, tier TEXT NOT NULL CHECK(tier IN ('pro','pro_plus')),
                    status TEXT NOT NULL CHECK(status IN ('active','cancel_at_period_end','expired','revoked')),
                    expires_at INTEGER NOT NULL, subscription_id TEXT NOT NULL DEFAULT '',
                    updated_at INTEGER NOT NULL)""")
                db.execute("""CREATE TABLE IF NOT EXISTS subscription_payment_events (
                    event_id TEXT PRIMARY KEY, payload_sha256 TEXT NOT NULL, processed_at INTEGER NOT NULL)""")
                db.execute("""CREATE TABLE IF NOT EXISTS subscription_notifications (
                    account_id TEXT NOT NULL, threshold_seconds INTEGER NOT NULL,
                    sent_at INTEGER NOT NULL, PRIMARY KEY(account_id, threshold_seconds))""")
            return
        # PostgreSQL schema is managed only by the migration runner.
        from .postgres_backend import migration_status
        status = migration_status(self.database_url)
        if status["pending"] or status["drifted"] or status["unknown"]:
            raise RuntimeError("PostgreSQL subscription schema is not ready; run migrations first")

    def save(self, account_id: str, subscription: Subscription, now: int):
        if not account_id or len(account_id) > 128 or type(now) is not int:
            raise ValueError("invalid account_id or timestamp")
        if self.sqlite_path:
            with sqlite3.connect(self.sqlite_path, timeout=10) as db:
                db.execute("""INSERT INTO subscriptions(account_id,tier,status,expires_at,subscription_id,updated_at)
                    VALUES(?,?,?,?,?,?) ON CONFLICT(account_id) DO UPDATE SET
                    tier=excluded.tier,status=excluded.status,expires_at=excluded.expires_at,
                    subscription_id=excluded.subscription_id,updated_at=excluded.updated_at""",
                    (account_id, subscription.tier, subscription.status.value,
                     subscription.expires_at, subscription.subscription_id, now))
            return
        with self._connect_pg() as db:
            with db.transaction():
                db.execute("""INSERT INTO subscriptions(account_id,tier,status,expires_at,subscription_id,updated_at)
                    VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT(account_id) DO UPDATE SET
                    tier=EXCLUDED.tier,status=EXCLUDED.status,expires_at=EXCLUDED.expires_at,
                    subscription_id=EXCLUDED.subscription_id,updated_at=EXCLUDED.updated_at""",
                    (account_id, subscription.tier, subscription.status.value,
                     subscription.expires_at, subscription.subscription_id, now))

    def get(self, account_id: str) -> Subscription | None:
        if self.sqlite_path:
            with sqlite3.connect(self.sqlite_path) as db:
                row = db.execute("SELECT tier,status,expires_at,subscription_id FROM subscriptions WHERE account_id=?",
                                 (account_id,)).fetchone()
        else:
            with self._connect_pg() as db:
                row = db.execute("SELECT tier,status,expires_at,subscription_id FROM subscriptions WHERE account_id=%s",
                                 (account_id,)).fetchone()
        if not row:
            return None
        return Subscription(row[0], SubscriptionStatus(row[1]), int(row[2]), row[3])

    def record_payment_event(self, event_id: str, raw_payload: bytes, now: int) -> bool:
        if not event_id or len(event_id) > 200 or not isinstance(raw_payload, bytes) or type(now) is not int:
            raise ValueError("invalid payment event")
        digest = hashlib.sha256(raw_payload).hexdigest()
        if self.sqlite_path:
            with sqlite3.connect(self.sqlite_path, timeout=10, isolation_level=None) as db:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute("SELECT payload_sha256 FROM subscription_payment_events WHERE event_id=?",
                                 (event_id,)).fetchone()
                if row:
                    db.rollback()
                    if row[0] != digest:
                        raise ValueError("payment event ID was replayed with different payload")
                    return False
                db.execute("INSERT INTO subscription_payment_events(event_id,payload_sha256,processed_at) VALUES(?,?,?)",
                           (event_id, digest, now))
                db.commit()
                return True
        with self._connect_pg() as db:
            with db.transaction():
                row = db.execute("""INSERT INTO subscription_payment_events(event_id,payload_sha256,processed_at)
                    VALUES(%s,%s,%s) ON CONFLICT(event_id) DO NOTHING RETURNING event_id""",
                    (event_id, digest, now)).fetchone()
                if row:
                    return True
                existing = db.execute("SELECT payload_sha256 FROM subscription_payment_events WHERE event_id=%s",
                                      (event_id,)).fetchone()
                if existing and existing[0] != digest:
                    raise ValueError("payment event ID was replayed with different payload")
                return False


    def apply_provider_event(self, *, event_id: str, raw_payload: bytes, account_id: str,
                             event_type: str, now: int, tier: str | None = None,
                             period_seconds: int | None = None,
                             subscription_id: str = "") -> tuple[bool, Subscription | None]:
        """Atomically claim a signed provider event and apply its entitlement change."""
        if not account_id or len(account_id) > 128 or not event_id or len(event_id) > 200:
            raise ValueError("invalid account or event identifier")
        if type(now) is not int or not isinstance(raw_payload, bytes):
            raise ValueError("invalid event payload or timestamp")
        digest = hashlib.sha256(raw_payload).hexdigest()
        def transition(current):
            if event_type == "payment.succeeded":
                if tier not in {"pro", "pro_plus"} or type(period_seconds) is not int or period_seconds <= 0:
                    raise ValueError("payment.succeeded requires a valid tier and positive period_seconds")
                base = max(now, current.expires_at) if current else now
                return Subscription(tier, SubscriptionStatus.ACTIVE, base + period_seconds,
                                    subscription_id or (current.subscription_id if current else ""))
            if current is None:
                raise ValueError("subscription event references an unknown account subscription")
            if event_type == "subscription.cancelled":
                from .subscriptions import cancel_at_period_end
                return cancel_at_period_end(current, now)
            if event_type == "subscription.expired":
                return Subscription(current.tier, SubscriptionStatus.EXPIRED,
                                    current.expires_at, current.subscription_id)
            if event_type in {"payment.refunded", "payment.chargeback", "subscription.revoked"}:
                from .subscriptions import revoke_subscription
                return revoke_subscription(current)
            raise ValueError("unsupported provider event type")
        if self.sqlite_path:
            with sqlite3.connect(self.sqlite_path, timeout=10, isolation_level=None) as db:
                db.execute("BEGIN IMMEDIATE")
                try:
                    prior = db.execute("SELECT payload_sha256 FROM subscription_payment_events WHERE event_id=?",
                                       (event_id,)).fetchone()
                    if prior:
                        if prior[0] != digest:
                            raise ValueError("payment event ID was replayed with different payload")
                        db.rollback()
                        return False, None
                    row = db.execute("SELECT tier,status,expires_at,subscription_id FROM subscriptions WHERE account_id=?",
                                     (account_id,)).fetchone()
                    current = Subscription(row[0], SubscriptionStatus(row[1]), int(row[2]), row[3]) if row else None
                    updated = transition(current)
                    db.execute("INSERT INTO subscription_payment_events(event_id,payload_sha256,processed_at) VALUES(?,?,?)",
                               (event_id, digest, now))
                    db.execute("""INSERT INTO subscriptions(account_id,tier,status,expires_at,subscription_id,updated_at)
                        VALUES(?,?,?,?,?,?) ON CONFLICT(account_id) DO UPDATE SET
                        tier=excluded.tier,status=excluded.status,expires_at=excluded.expires_at,
                        subscription_id=excluded.subscription_id,updated_at=excluded.updated_at""",
                        (account_id, updated.tier, updated.status.value, updated.expires_at, updated.subscription_id, now))
                    db.commit()
                    return True, updated
                except Exception:
                    db.rollback()
                    raise
        with self._connect_pg() as db:
            with db.transaction():
                db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ("event:" + event_id,))
                db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ("account:" + account_id,))
                prior = db.execute("SELECT payload_sha256 FROM subscription_payment_events WHERE event_id=%s",
                                   (event_id,)).fetchone()
                if prior:
                    if prior[0] != digest:
                        raise ValueError("payment event ID was replayed with different payload")
                    return False, None
                row = db.execute("""SELECT tier,status,expires_at,subscription_id FROM subscriptions
                    WHERE account_id=%s FOR UPDATE""", (account_id,)).fetchone()
                current = Subscription(row[0], SubscriptionStatus(row[1]), int(row[2]), row[3]) if row else None
                updated = transition(current)
                db.execute("INSERT INTO subscription_payment_events(event_id,payload_sha256,processed_at) VALUES(%s,%s,%s)",
                           (event_id, digest, now))
                db.execute("""INSERT INTO subscriptions(account_id,tier,status,expires_at,subscription_id,updated_at)
                    VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT(account_id) DO UPDATE SET
                    tier=EXCLUDED.tier,status=EXCLUDED.status,expires_at=EXCLUDED.expires_at,
                    subscription_id=EXCLUDED.subscription_id,updated_at=EXCLUDED.updated_at""",
                    (account_id, updated.tier, updated.status.value, updated.expires_at, updated.subscription_id, now))
                return True, updated

    def mark_notification_sent(self, account_id: str, threshold_seconds: int, now: int) -> bool:
        if not account_id or type(threshold_seconds) is not int or threshold_seconds not in (7*86400,3*86400,0):
            raise ValueError("invalid notification key")
        if self.sqlite_path:
            with sqlite3.connect(self.sqlite_path, timeout=10) as db:
                cur = db.execute("INSERT OR IGNORE INTO subscription_notifications(account_id,threshold_seconds,sent_at) VALUES(?,?,?)",
                                 (account_id, threshold_seconds, now))
                return cur.rowcount == 1
        with self._connect_pg() as db:
            with db.transaction():
                row = db.execute("""INSERT INTO subscription_notifications(account_id,threshold_seconds,sent_at)
                    VALUES(%s,%s,%s) ON CONFLICT DO NOTHING RETURNING account_id""",
                    (account_id, threshold_seconds, now)).fetchone()
                return row is not None
''',
"license_server/payment_webhook.py": r'''
"""Provider-neutral HMAC webhook verification contract; no provider is enabled by default."""
from __future__ import annotations
import hashlib
import hmac
import json

def verify_hmac_webhook(raw_body: bytes, *, event_id: str, timestamp: str,
                        signature: str, secret: bytes, now: int,
                        tolerance_seconds: int = 300) -> dict:
    if not isinstance(raw_body, bytes) or not raw_body or len(raw_body) > 256 * 1024:
        raise ValueError("invalid webhook body")
    if (not isinstance(event_id, str) or not event_id or len(event_id) > 200
            or any(ch.isspace() for ch in event_id)
            or not isinstance(timestamp, str) or not timestamp.isascii() or not timestamp.isdigit()
            or not isinstance(signature, str) or type(now) is not int
            or type(tolerance_seconds) is not int or tolerance_seconds < 1):
        raise ValueError("invalid webhook metadata")
    if not isinstance(secret, bytes) or len(secret) < 32:
        raise ValueError("webhook secret must contain at least 32 bytes")
    event_time = int(timestamp)
    if abs(now - event_time) > tolerance_seconds:
        raise PermissionError("webhook timestamp outside allowed tolerance")
    signed = timestamp.encode("ascii") + b"." + event_id.encode("utf-8") + b"." + raw_body
    expected = hmac.new(secret, signed, hashlib.sha256).hexdigest()
    supplied = signature.removeprefix("sha256=")
    if not hmac.compare_digest(expected, supplied):
        raise PermissionError("webhook signature is invalid")
    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("webhook payload must be valid UTF-8 JSON") from exc
    if not isinstance(payload, dict):
        raise ValueError("webhook payload must be a JSON object")
    payload_event_id = payload.get("id")
    if payload_event_id is not None and str(payload_event_id) != event_id:
        raise PermissionError("webhook event ID does not match signed payload")
    return payload
''',
"license_server/migrations/0009_subscription_lifecycle.sql": r'''
CREATE TABLE subscriptions (
    account_id TEXT PRIMARY KEY,
    tier TEXT NOT NULL CHECK (tier IN ('pro', 'pro_plus')),
    status TEXT NOT NULL CHECK (status IN ('active', 'cancel_at_period_end', 'expired', 'revoked')),
    expires_at BIGINT NOT NULL CHECK (expires_at >= 0),
    subscription_id TEXT NOT NULL DEFAULT '',
    updated_at BIGINT NOT NULL
);
CREATE TABLE subscription_payment_events (
    event_id TEXT PRIMARY KEY,
    payload_sha256 CHAR(64) NOT NULL,
    processed_at BIGINT NOT NULL
);
CREATE TABLE subscription_notifications (
    account_id TEXT NOT NULL,
    threshold_seconds BIGINT NOT NULL CHECK (threshold_seconds IN (604800, 259200, 0)),
    sent_at BIGINT NOT NULL,
    PRIMARY KEY (account_id, threshold_seconds)
);
''',
"license_server/subscription_service.py": r'''
"""Signed provider webhook orchestration for subscription lifecycle."""
from __future__ import annotations
from .payment_webhook import verify_hmac_webhook

class SubscriptionLifecycleService:
    def __init__(self, store, webhook_secret: bytes, *, tolerance_seconds: int = 300):
        if not isinstance(webhook_secret, bytes) or len(webhook_secret) < 32:
            raise ValueError("webhook secret must contain at least 32 bytes")
        self.store = store
        self.webhook_secret = webhook_secret
        self.tolerance_seconds = tolerance_seconds

    def handle_webhook(self, *, raw_body: bytes, event_id: str, timestamp: str,
                       signature: str, now: int):
        payload = verify_hmac_webhook(
            raw_body, event_id=event_id, timestamp=timestamp, signature=signature,
            secret=self.webhook_secret, now=now,
            tolerance_seconds=self.tolerance_seconds,
        )
        if str(payload.get("id", "")) != event_id:
            raise PermissionError("webhook payload must contain the matching event ID")
        account_id = payload.get("account_id")
        event_type = payload.get("type")
        if not isinstance(account_id, str) or not isinstance(event_type, str):
            raise ValueError("webhook must contain account_id and type")
        return self.store.apply_provider_event(
            event_id=event_id, raw_payload=raw_body, account_id=account_id,
            event_type=event_type, now=now, tier=payload.get("tier"),
            period_seconds=payload.get("period_seconds"),
            subscription_id=payload.get("subscription_id", ""),
        )
''',
"tests/test_license_server_stage44_store.py": r'''
import hashlib, hmac, json
import pytest
from license_server.subscription_store import SubscriptionStore
from license_server.subscriptions import Subscription, SubscriptionStatus
from license_server.payment_webhook import verify_hmac_webhook

def test_sqlite_subscription_persistence_and_free_tier_record(tmp_path):
    store=SubscriptionStore(sqlite_path=str(tmp_path/"license.sqlite3")); store.initialize()
    sub=Subscription("pro_plus",SubscriptionStatus.ACTIVE,500,"sub-1")
    store.save("acct-1",sub,100)
    assert store.get("acct-1")==sub
    store.save("acct-1",Subscription("pro_plus",SubscriptionStatus.EXPIRED,500,"sub-1"),500)
    assert store.get("acct-1").status==SubscriptionStatus.EXPIRED

def test_payment_event_ledger_is_idempotent_and_detects_payload_conflict(tmp_path):
    store=SubscriptionStore(sqlite_path=str(tmp_path/"license.sqlite3")); store.initialize()
    assert store.record_payment_event("evt-1",b'{"ok":true}',100) is True
    assert store.record_payment_event("evt-1",b'{"ok":true}',101) is False
    with pytest.raises(ValueError):
        store.record_payment_event("evt-1",b'{"ok":false}',102)

def test_notification_delivery_claim_is_once_only(tmp_path):
    store=SubscriptionStore(sqlite_path=str(tmp_path/"license.sqlite3")); store.initialize()
    assert store.mark_notification_sent("acct-1",604800,100) is True
    assert store.mark_notification_sent("acct-1",604800,101) is False

def test_webhook_signature_timestamp_and_payload():
    secret=b"s"*32; body=json.dumps({"type":"payment.succeeded"}).encode(); ts="1000"
    sig=hmac.new(secret,ts.encode()+b"."+b"evt-1"+b"."+body,hashlib.sha256).hexdigest()
    assert verify_hmac_webhook(body,event_id="evt-1",timestamp=ts,signature="sha256="+sig,
                               secret=secret,now=1000)["type"]=="payment.succeeded"
    with pytest.raises(PermissionError):
        verify_hmac_webhook(body,event_id="evt-1",timestamp=ts,signature="00",
                            secret=secret,now=1000)
    with pytest.raises(PermissionError):
        verify_hmac_webhook(body,event_id="evt-1",timestamp=ts,signature=sig,
                            secret=secret,now=2000)

def test_payment_webhook_route_is_opt_in(tmp_path, monkeypatch):
    import base64
    from license_server.app import create_app
    from license_server.config import LicenseServerSettings
    monkeypatch.delenv("LICENSE_PAYMENT_WEBHOOK_SECRET", raising=False)
    monkeypatch.delenv("LICENSE_SERVER_DATABASE_URL", raising=False)
    settings=LicenseServerSettings(
        database_path=str(tmp_path/"api.sqlite3"), signing_key_id="test-key",
        signing_private_key=b"k"*32, key_pepper=b"p"*32, admin_token="a"*32)
    app=create_app(settings)
    assert not any(getattr(route,"path",None)=="/v1/webhooks/payment" for route in app.routes)
    monkeypatch.setenv("LICENSE_PAYMENT_WEBHOOK_SECRET",
                       base64.urlsafe_b64encode(b"w"*32).decode().rstrip("="))
    app=create_app(settings)
    assert any(getattr(route,"path",None)=="/v1/webhooks/payment" for route in app.routes)

def test_signed_provider_events_atomically_renew_cancel_and_revoke(tmp_path):
    from license_server.subscription_service import SubscriptionLifecycleService
    store=SubscriptionStore(sqlite_path=str(tmp_path/"lifecycle.sqlite3")); store.initialize()
    secret=b"w"*32; service=SubscriptionLifecycleService(store,secret)
    def send(event):
        body=json.dumps(event,separators=(",",":")).encode(); ts="1000"
        sig=hmac.new(secret,ts.encode()+b"."+event["id"].encode()+b"."+body,hashlib.sha256).hexdigest()
        return service.handle_webhook(raw_body=body,event_id=event["id"],timestamp=ts,
                                      signature=sig,now=1000)
    event={"id":"evt-pay-1","type":"payment.succeeded","account_id":"acct-2",
           "tier":"pro_plus","period_seconds":30*86400,"subscription_id":"sub-2"}
    applied, sub=send(event)
    assert applied and sub.tier=="pro_plus" and sub.expires_at==1000+30*86400
    replay, replay_sub=send(event)
    assert replay is False and replay_sub is None
    cancel={"id":"evt-cancel-1","type":"subscription.cancelled","account_id":"acct-2"}
    applied, sub=send(cancel)
    assert applied and sub.status==SubscriptionStatus.CANCEL_AT_PERIOD_END
    refund={"id":"evt-refund-1","type":"payment.refunded","account_id":"acct-2"}
    applied, sub=send(refund)
    assert applied and sub.status==SubscriptionStatus.REVOKED
    assert store.get("acct-2").status==SubscriptionStatus.REVOKED
''',


"tests/test_license_manager_stage44_expiry.py": r'''
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
from intelligence_engine.license_manager import verify_license_token, build_token_for_test, Entitlement

def make_token(now, expires_at):
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw)
    payload = {
        "schema_version": 1, "tier": "pro_plus", "license_id": "lic-stage44",
        "device_id": "d" * 32, "issued_at": now - 60,
        "refresh_after": min(now + 3600, expires_at),
        "offline_grace_until": min(expires_at, min(now + 3600, expires_at) + 72 * 3600),
        "expires_at": expires_at,
    }
    token = build_token_for_test(payload, private, "stage44-test")
    return token, {"stage44-test": public}

def test_expiry_warning_appears_at_seven_and_three_day_thresholds():
    now=2_000_000
    token, keys=make_token(now,now+6*86400)
    result=verify_license_token(token,device_id="d"*32,public_keys=keys,now=now)
    assert result["tier"]=="pro_plus" and result["renewal_notice"]=="7d"
    token, keys=make_token(now,now+2*86400)
    result=verify_license_token(token,device_id="d"*32,public_keys=keys,now=now)
    assert result["renewal_notice"]=="3d" and result["days_remaining"]==2
    entitlement=Entitlement(tier=result["tier"],status=result["status"],
                             expires_at=result["expires_at"],renewal_notice=result["renewal_notice"])
    assert "3 дня" in entitlement.status_label
    import time
    assert time.strftime("%d.%m.%Y", time.localtime(entitlement.expires_at)) in entitlement.status_label

def test_expiry_notice_claim_is_once_per_expiry_threshold(tmp_path, monkeypatch):
    from intelligence_engine.license_manager import LicenseManager
    manager=LicenseManager(tmp_path/"cache.json",tmp_path/"device.json")
    monkeypatch.setattr(manager,"_save_cache",lambda:None)
    manager.entitlement=Entitlement(tier="pro",status="active",expires_at=500,
                                    renewal_notice="7d")
    assert manager.claim_expiry_notice()=="7d"
    assert manager.claim_expiry_notice() is None
    manager.entitlement=Entitlement(tier="pro",status="active",expires_at=500,
                                    renewal_notice="3d")
    assert manager.claim_expiry_notice()=="3d"
    manager.entitlement=Entitlement(tier="pro",status="expired",expires_at=500)
    assert manager.claim_expiry_notice()=="expired"
    assert manager.claim_expiry_notice() is None

def test_desktop_app_gates_paid_workflows_and_checks_expiry():
    import ast
    from pathlib import Path
    tree=ast.parse((Path(__file__).resolve().parents[1]/"app.py").read_text(encoding="utf-8"))
    app=next(node for node in tree.body if isinstance(node,ast.ClassDef) and node.name=="App")
    methods={node.name:node for node in app.body if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef))}
    expected={
        "lookup_player":"player_analytics",
        "run_team_draft_optimizer":"team_draft",
        "load_build":"smart_builds_advanced",
        "analyze_replay":"replay_analyzer",
        "load_performance":"player_analytics",
        "performance_loaded":"player_analytics",
        "load_enemy":"advanced_enemy_intelligence",
        "enemy_loaded":"advanced_enemy_intelligence",
        "online_match_loaded":"replay_analyzer",
    }
    for method_name,feature in expected.items():
        assert method_name in methods
        assert any(
            isinstance(node,ast.Call)
            and isinstance(node.func,ast.Attribute)
            and node.func.attr=="_require_feature"
            and len(node.args)>=1
            and isinstance(node.args[0],ast.Constant)
            and node.args[0].value==feature
            for node in ast.walk(methods[method_name])
        ), f"{method_name} must enforce {feature}"
    for method_name,feature in (
        ("_refresh_live_player_telemetry","live_player_intelligence"),
        ("_refresh_gep_live_match","advanced_enemy_intelligence"),
        ("scan_enemy_pick_region","advanced_enemy_intelligence"),
        ("page_enemy","advanced_enemy_intelligence"),
    ):
        assert any(
            isinstance(node,ast.Call)
            and isinstance(node.func,ast.Attribute)
            and node.func.attr=="allows"
            and node.args and isinstance(node.args[0],ast.Constant)
            and node.args[0].value==feature
            for node in ast.walk(methods[method_name])
        ), f"{method_name} must enforce {feature}"
    assert "_check_license_lifecycle" in methods
    assert any(isinstance(node,ast.Attribute) and node.attr=="_license_watch_timer"
               for node in ast.walk(methods["__init__"]))

def test_free_tier_excludes_all_paid_feature_entitlements():
    from intelligence_engine.license_manager import features_for_tier
    free=set(features_for_tier("free"))
    pro=set(features_for_tier("pro"))
    assert "basic_draft" in free and "game_overlay" in free
    assert "replay_analyzer" not in free and "team_draft" not in free
    assert "replay_analyzer" in pro and "team_draft" in pro

def test_exact_expiry_boundary_removes_paid_tier():
    now=2_000_000
    token, keys=make_token(now,now)
    result=verify_license_token(token,device_id="d"*32,public_keys=keys,now=now)
    assert result["tier"]=="free" and result["status"]=="expired"
    assert result["renewal_notice"] is None
''',

"STAGE44_LICENSE_LIFECYCLE_RU.md": """# Stage 44 — License Lifecycle & Subscription Management

## Реализованное доменное ядро
- При now >= expires_at платный уровень становится free; запись лицензии и локальные данные не удаляются.
- Напоминания с порогами 7 дней, 3 дня и в дату окончания. Доставка и отметка отправки требуют внешнего планировщика.
- Отмена подписки в конце оплаченного периода сохраняет доступ до expires_at.
- Продление допускается только после доверенного подтверждения оплаты. Идентификатор события обеспечивает идемпотентность повторного webhook.
- После истечения периода продление начинает новый срок с момента подтверждённой оплаты; до истечения — добавляет срок к текущему expiry.
- Офлайн grace не продлевает оплаченный срок; 72-часовой механизм Stage 39 относится только к временной недоступности сервера.

## Добавленная инфраструктура Stage 44
- Постоянное хранение подписок, обработанных payment event IDs и отметок уведомлений в SQLite; PostgreSQL использует миграцию 0009.
- Идемпотентный event ledger: повторное событие игнорируется, тот же event ID с другим payload отклоняется.
- Provider-neutral HMAC webhook verifier с проверкой подписи, временного окна и размера тела. Он не подключён к реальному провайдеру и не должен считать оплату подтверждённой без проверки подписи и статуса события.
- Уведомления можно безопасно claim-ить один раз на аккаунт и порог.

## Подключённый обработчик событий
- SubscriptionLifecycleService принимает только HMAC-подписанный webhook с ограниченным временным окном.
- Поддерживает канонические события: payment.succeeded, subscription.cancelled, subscription.expired, payment.refunded, payment.chargeback и subscription.revoked.
- Событие и изменение подписки фиксируются в одной транзакции. Повтор события не продлевает срок повторно; тот же ID с изменённым телом отклоняется.
- Это общий адаптерный контракт, а не подключение конкретного платёжного провайдера. До production нужно адаптировать реальные названия/поля событий провайдера и хранить webhook secret в секрет-хранилище.

## Уведомления в desktop-клиенте
- Клиент показывает предупреждение при запуске: за 7 дней и за 3 дня до окончания, а также отдельное сообщение после истечения.
- Показ каждого порога запоминается в защищённом локальном кэше лицензии и не повторяется при каждом запуске. Новый срок действия после продления формирует новые ключи уведомлений.
- Клиент перепроверяет срок действия каждую минуту, поэтому истечение во время открытой сессии тоже переключает права на FREE.
- PRO-операции Player Analytics, Team Draft, Smart Builds, Replay Analyzer и Enemy Intelligence проверяют подписанный entitlement перед выполнением. Базовый драфт и игровой оверлей остаются бесплатными.
- На странице Настройки отображаются тариф, статус и точная дата окончания. При истечении включается FREE; пользовательские файлы и игровые настройки не удаляются.

## Границы этапа
HTTP endpoint /v1/webhooks/payment подключается только при заданном LICENSE_PAYMENT_WEBHOOK_SECRET (32 байта в base64url); без секрета маршрут отсутствует. Endpoint ограничивает частоту запросов и возвращает только факт принятия события. Сам конкретный платёжный провайдер, авторизация личного кабинета, scheduler, email/in-app доставка и привязка UI клиента к серверному entitlement ещё не подключены. Автоматическое списание пока не включено.
"""
}
for rel, content in files.items():
    path = ROOT / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_text(encoding="utf-8") == content.lstrip():
            continue
        raise SystemExit(f"Stage 44 target already exists with different content: {rel}")
    path.write_text(content.lstrip(), encoding="utf-8")

# Wire the signed webhook handler into the existing FastAPI license service.
api_path = ROOT / "license_server" / "app.py"
if api_path.is_file():
    api = api_path.read_text(encoding="utf-8")
    import_anchor = "import secrets\n"
    if "from license_server.subscription_store import SubscriptionStore" not in api:
        if import_anchor not in api:
            raise SystemExit("Stage 44 API import anchor missing")
        api = api.replace(import_anchor, "import secrets\nimport base64\nimport os\n", 1)
        service_anchor = "from license_server.service import LicenseService, ServiceError\n"
        if service_anchor not in api:
            raise SystemExit("Stage 44 API service import anchor missing")
        api = api.replace(service_anchor, service_anchor +
            "from license_server.subscription_store import SubscriptionStore\n"
            "from license_server.subscription_service import SubscriptionLifecycleService\n", 1)
    route_anchor = "    app.state.license_service = service\n"
    route_code = r'''
    webhook_secret_text = os.getenv("LICENSE_PAYMENT_WEBHOOK_SECRET", "").strip()
    if webhook_secret_text:
        try:
            webhook_secret = base64.b64decode(
                webhook_secret_text + "=" * (-len(webhook_secret_text) % 4),
                altchars=b"-_", validate=True,
            )
        except Exception as exc:
            raise RuntimeError("LICENSE_PAYMENT_WEBHOOK_SECRET must be base64url encoded") from exc
        if len(webhook_secret) != 32:
            raise RuntimeError("LICENSE_PAYMENT_WEBHOOK_SECRET must decode to exactly 32 bytes")
        database_url = os.getenv("LICENSE_SERVER_DATABASE_URL", "").strip()
        if database_url:
            subscription_store = SubscriptionStore(database_url=database_url)
        else:
            subscription_store = SubscriptionStore(sqlite_path=service.settings.database_path)
        subscription_store.initialize()
        lifecycle = SubscriptionLifecycleService(subscription_store, webhook_secret)
        app.state.subscription_lifecycle = lifecycle

        @app.post("/v1/webhooks/payment", include_in_schema=False)
        async def payment_webhook(
            request: Request,
            x_event_id: str = Header(...),
            x_timestamp: str = Header(...),
            x_signature: str = Header(...),
        ):
            now = int(service.clock())
            peer = request.client.host if request.client else "unknown"
            allowed = service.store.consume_rate_limit(
                peer, scope="payment-webhook",
                limit=max(120, service.settings.refresh_limit),
                window_seconds=service.settings.activation_window_seconds,
                now=now,
            )
            if not allowed:
                raise ServiceError(429, "webhook_rate_limited", "Webhook rate limit exceeded")
            try:
                applied, _subscription = lifecycle.handle_webhook(
                    raw_body=await request.body(), event_id=x_event_id,
                    timestamp=x_timestamp, signature=x_signature, now=now,
                )
            except PermissionError as exc:
                raise ServiceError(401, "invalid_webhook", "Webhook verification failed") from exc
            except (ValueError, TypeError) as exc:
                raise ServiceError(400, "invalid_webhook_event", "Webhook event was rejected") from exc
            return {"accepted": True, "applied": applied}
'''
    if route_code.strip() not in api:
        if route_anchor not in api:
            raise SystemExit("Stage 44 API route insertion anchor missing")
        api = api.replace(route_anchor, route_anchor + route_code + "\n", 1)
    api_path.write_text(api, encoding="utf-8")


deployment_doc = ROOT / "LICENSE_SERVER_DEPLOYMENT_RU.md"
webhook_docs = """
## Stage 44 — подписки и платёжные webhook

Маршрут `POST /v1/webhooks/payment` включается только при настройке
`LICENSE_PAYMENT_WEBHOOK_SECRET`. Значение — base64url от ровно 32 случайных
байт; хранить его только в secret manager/environment, не в Git и не в ZIP.

Подпись: `HMAC-SHA256(secret, timestamp + "." + event_id + "." + raw_body)`.
Передавать заголовки `X-Event-Id`, `X-Timestamp`, `X-Signature: sha256=<hex>`.
Timestamp должен быть в пределах 300 секунд от времени сервера. Идентификатор
события обязан совпадать с JSON-полем `id`. Размер запроса ограничен API middleware.

Канонические события адаптера:
- `payment.succeeded`: обязательны `account_id`, `tier` (pro/pro_plus),
  `period_seconds` (положительное целое); необязательно `subscription_id`.
- `subscription.cancelled`: сохраняет доступ до уже оплаченного `expires_at`.
- `subscription.expired`: фиксирует окончание срока.
- `payment.refunded`, `payment.chargeback`, `subscription.revoked`:
  немедленно снимают платные права.

Повторный event ID с тем же телом безопасно игнорируется; тот же ID с другим
телом отклоняется. Обновление подписки и запись события атомарны. Для PostgreSQL
перед включением webhook применить миграции до `0009_subscription_lifecycle.sql`.

Это provider-neutral контракт, не готовая интеграция Stripe/PayPal/иной платформы:
перед production необходимо реализовать и проверить маппинг реальных подписанных
событий выбранного провайдера. Без `LICENSE_PAYMENT_WEBHOOK_SECRET` endpoint не
регистрируется и платёжные события не принимаются.
"""
if deployment_doc.is_file():
    current = deployment_doc.read_text(encoding="utf-8")
    if "## Stage 44 — подписки и платёжные webhook" not in current:
        deployment_doc.write_text(current.rstrip() + "\n\n" + webhook_docs.strip() + "\n", encoding="utf-8")


# Client-side expiry visibility; paid feature enforcement still comes from the signed server token.
manager_path = ROOT / "intelligence_engine" / "license_manager.py"
if manager_path.is_file():
    manager = manager_path.read_text(encoding="utf-8")
    if "import time\n" not in manager:
        future_anchor = "from __future__ import annotations\n"
        if future_anchor in manager:
            manager = manager.replace(future_anchor, future_anchor + "import time\n", 1)
        else:
            manager = "import time\n" + manager
    old_expiry = "    if current > expires_at:\n        status = \"expired\""
    new_expiry = "    if current >= expires_at:\n        status = \"expired\""
    if old_expiry in manager:
        manager = manager.replace(old_expiry, new_expiry, 1)

    init_anchor = "        self.last_seen_at = None\n        self.token = None\n"
    init_replacement = "        self.last_seen_at = None\n        self.expiry_notice_shown_for = None\n        self.token = None\n"
    if init_anchor in manager:
        manager = manager.replace(init_anchor, init_replacement, 1)
    cache_anchor = "        self.last_seen_at = last_seen if type(last_seen) is int else None\n"
    cache_replacement = cache_anchor + "        notice_key = record.get('expiry_notice_shown_for')\n        self.expiry_notice_shown_for = notice_key if isinstance(notice_key, str) else None\n"
    if cache_anchor in manager and "self.expiry_notice_shown_for = notice_key" not in manager:
        manager = manager.replace(cache_anchor, cache_replacement, 1)
    save_anchor = '''            "last_seen_at": self.last_seen_at,
        })'''
    save_replacement = '''            "last_seen_at": self.last_seen_at,
            "expiry_notice_shown_for": self.expiry_notice_shown_for,
        })'''
    if save_anchor in manager:
        manager = manager.replace(save_anchor, save_replacement, 1)
    clear_anchor = "        self.last_seen_at = None\n        try:\n            self.cache_path.unlink"
    clear_replacement = "        self.last_seen_at = None\n        self.expiry_notice_shown_for = None\n        try:\n            self.cache_path.unlink"
    if clear_anchor in manager:
        manager = manager.replace(clear_anchor, clear_replacement, 1)
    if "def claim_expiry_notice(self)" not in manager:
        allows_anchor = "    def allows(self, feature: str) -> bool:\n        return self.entitlement.allows(feature)\n"
        claim_method = '''    def claim_expiry_notice(self) -> str | None:
        """Return each expiry reminder once per token expiry and threshold."""
        notice = self.entitlement.renewal_notice
        if self.entitlement.status == "expired":
            notice = "expired"
        if notice not in ("7d", "3d", "expired"):
            return None
        key = f"{self.entitlement.expires_at}:{notice}"
        if self.expiry_notice_shown_for == key:
            return None
        self.expiry_notice_shown_for = key
        try:
            self._save_cache()
        except (OSError, ValueError, TypeError):
            pass
        return notice

'''
        if allows_anchor not in manager:
            raise SystemExit("Stage 44 license manager notice method anchor missing")
        manager = manager.replace(allows_anchor, claim_method + allows_anchor, 1)
    if '"renewal_notice":' not in manager:
        old_return = '''    return {
        "tier": effective_tier,
        "status": status,
        "license_id": license_id,
        "issued_at": issued_at,
        "expires_at": expires_at,
        "refresh_after": refresh_after,
        "offline_grace_until": offline_grace_until,
        "features": features_for_tier(effective_tier),
        "token_payload": payload,
    }
'''
        new_return = '''    remaining_seconds = max(0, expires_at - current)
    days_remaining = (remaining_seconds + 86399) // 86400
    renewal_notice = None
    if current < expires_at and remaining_seconds <= 3 * 86400:
        renewal_notice = "3d"
    elif current < expires_at and remaining_seconds <= 7 * 86400:
        renewal_notice = "7d"
    return {
        "tier": effective_tier,
        "status": status,
        "license_id": license_id,
        "issued_at": issued_at,
        "expires_at": expires_at,
        "refresh_after": refresh_after,
        "offline_grace_until": offline_grace_until,
        "days_remaining": days_remaining,
        "renewal_notice": renewal_notice,
        "features": features_for_tier(effective_tier),
        "token_payload": payload,
    }
'''
        if old_return not in manager:
            raise SystemExit("Stage 44 license manager token result anchor missing")
        manager = manager.replace(old_return, new_return, 1)
    old_entitlement = '''    features: tuple[str, ...] = ()

    @property
    def tier_label'''
    new_entitlement = '''    features: tuple[str, ...] = ()
    days_remaining: int | None = None
    renewal_notice: str | None = None

    @property
    def tier_label'''
    if old_entitlement in manager:
        manager = manager.replace(old_entitlement, new_entitlement, 1)
    old_status_label = '''    def status_label(self) -> str:
        return STATUS_LABELS.get(self.status, STATUS_LABELS["invalid"])
'''
    new_status_label = '''    def status_label(self) -> str:
        base = STATUS_LABELS.get(self.status, STATUS_LABELS["invalid"])
        date_label = ""
        if self.expires_at > 0:
            date_label = " · действует до " + time.strftime("%d.%m.%Y", time.localtime(self.expires_at))
        if self.renewal_notice == "3d":
            return base + date_label + " · срок истекает через 3 дня"
        if self.renewal_notice == "7d":
            return base + date_label + " · срок истекает в течение 7 дней"
        return base + date_label
'''
    if old_status_label in manager:
        manager = manager.replace(old_status_label, new_status_label, 1)
    old_entitlement_build = '''            features=tuple(result.get("features", ())),
        )'''
    new_entitlement_build = '''            features=tuple(result.get("features", ())),
            days_remaining=result.get("days_remaining"),
            renewal_notice=result.get("renewal_notice"),
        )'''
    if old_entitlement_build in manager:
        manager = manager.replace(old_entitlement_build, new_entitlement_build, 1)
    old_activate_build = '''            expires_at=result["expires_at"], features=tuple(result["features"]),
        )'''
    new_activate_build = '''            expires_at=result["expires_at"], features=tuple(result["features"]),
            days_remaining=result.get("days_remaining"),
            renewal_notice=result.get("renewal_notice"),
        )'''
    if old_activate_build in manager:
        manager = manager.replace(old_activate_build, new_activate_build, 1)

    manager_path.write_text(manager, encoding="utf-8")

# Show one-time 7-day / 3-day / expired notices in the desktop application.
app_path = ROOT / "app.py"
if app_path.is_file():
    app_source = app_path.read_text(encoding="utf-8")
    show_anchor = '        self.show_page("Overview")\n'
    if "self._show_license_lifecycle_notice()" not in app_source:
        if show_anchor not in app_source:
            raise SystemExit("Stage 44 app startup notice anchor missing")
        app_source = app_source.replace(
            show_anchor,
            show_anchor
            + "        self._show_license_lifecycle_notice()\n"
            + "        self._license_watch_timer = QTimer(self)\n"
            + "        self._license_watch_timer.setInterval(60000)\n"
            + "        self._license_watch_timer.timeout.connect(self._check_license_lifecycle)\n"
            + "        self._license_watch_timer.start()\n",
            1,
        )
    method_anchor = "    def _refresh_license_status_label(self):\n"
    notice_method = '''    def _show_license_lifecycle_notice(self):
        manager = getattr(self, "license_manager", None)
        if manager is None:
            return
        notice = manager.claim_expiry_notice()
        messages = {
            "7d": "Лицензия PRO/PRO+ истекает в течение 7 дней. Продлить её можно в Настройках.",
            "3d": "Лицензия PRO/PRO+ истекает через 3 дня. Продлите её в Настройках.",
            "expired": "Срок лицензии PRO/PRO+ истёк. Включён FREE; ваши данные и настройки сохранены.",
        }
        if notice in messages:
            self.statusBar().showMessage(messages[notice], 15000)

'''
    if notice_method.strip() not in app_source:
        if method_anchor not in app_source:
            raise SystemExit("Stage 44 app notice method anchor missing")
        app_source = app_source.replace(method_anchor, notice_method + method_anchor, 1)
    refresh_anchor = '            f"Доступно функций: {len(entitlement.features)}"\n        )\n'
    refresh_replacement = refresh_anchor + "        self._show_license_lifecycle_notice()\n"
    if "self._show_license_lifecycle_notice()" not in app_source[app_source.index(method_anchor):]:
        if refresh_anchor not in app_source:
            raise SystemExit("Stage 44 app license status refresh anchor missing")
        app_source = app_source.replace(refresh_anchor, refresh_replacement, 1)

    gate_anchor = '    def _show_license_lifecycle_notice(self):\n'
    check_method = '''    def _check_license_lifecycle(self):
        manager = getattr(self, "license_manager", None)
        if manager is None:
            return
        previous_tier = manager.entitlement.tier
        try:
            updated = manager.refresh()
        except (OSError, ValueError, TypeError):
            return
        self._refresh_license_status_label()
        self._show_license_lifecycle_notice()
        if previous_tier in ("pro", "pro_plus") and updated.tier == "free" and updated.status == "refresh_required":
            self.statusBar().showMessage(
                "Нужна онлайн-проверка лицензии. PRO временно приостановлен; подключись к серверу в Настройках.",
                15000,
            )

'''
    if "def _check_license_lifecycle(self)" not in app_source:
        if gate_anchor not in app_source:
            raise SystemExit("Stage 44 license timer method anchor missing")
        app_source = app_source.replace(gate_anchor, check_method + gate_anchor, 1)

    gate_anchor = '    def _show_license_lifecycle_notice(self):\n'
    gate_method = '''    def _require_feature(self, feature: str, feature_label: str) -> bool:
        manager = getattr(self, "license_manager", None)
        if manager is not None and manager.allows(feature):
            return True
        required = "PRO+" if feature in {
            "team_workspace", "shared_team_settings", "multi_match_team_reports",
            "advanced_training_reports", "cloud_sync",
        } else "PRO"
        current = manager.entitlement.tier_label if manager is not None else "FREE"
        QMessageBox.information(
            self, "Функция по подписке",
            f"{feature_label} доступна в тарифе {required}.\\n"
            f"Текущий тариф: {current}. Данные и настройки сохранены; открой Настройки → Лицензия.",
        )
        self.show_page("Settings")
        return False

'''
    if gate_method.strip() not in app_source:
        if gate_anchor not in app_source:
            raise SystemExit("Stage 44 feature gate insertion anchor missing")
        app_source = app_source.replace(gate_anchor, gate_method + gate_anchor, 1)

    guards = {
        "    def lookup_player(self):\n": '        if not self._require_feature("player_analytics", "Player Analytics"): return\n',
        "    def run_team_draft_optimizer(self):\n": '        if not self._require_feature("team_draft", "Team Draft Intelligence"): return\n',
        "    def load_build(self):\n": '        if not self._require_feature("smart_builds_advanced", "Smart Builds"): return\n',
        "    def analyze_replay(self):\n": '        if not self._require_feature("replay_analyzer", "Replay Analyzer"): return\n',
        "    def load_performance(self):\n": '        if not self._require_feature("player_analytics", "Player Analytics"): return\n',
        "    def performance_loaded(self,matches):\n": '        if not self._require_feature("player_analytics", "Player Analytics"): return\n',
        "    def load_enemy(self):\n": '        if not self._require_feature("advanced_enemy_intelligence", "Enemy Intelligence"): return\n',
        "    def enemy_loaded(self,data):\n": '        if not self._require_feature("advanced_enemy_intelligence", "Enemy Intelligence"): return\n',
        "    def online_match_loaded(self,data):\n": '        if not self._require_feature("replay_analyzer", "Replay Analyzer"): return\n',
    }
    for method_anchor, guard in guards.items():
        method_position = app_source.find(method_anchor)
        if method_position < 0:
            raise SystemExit("Stage 44 feature gate method anchor missing: " + method_anchor.strip())
        next_method = app_source.find("\n    def ", method_position + len(method_anchor))
        method_block = app_source[method_position:next_method if next_method >= 0 else len(app_source)]
        if guard.strip() not in method_block:
            app_source = app_source.replace(method_anchor, method_anchor + guard, 1)

    live_anchor = '        snapshot = self._live_player_telemetry.snapshot()\n'
    live_guard = '        if not self.license_manager.allows("live_player_intelligence"):\n            label.setText("LIVE PLAYER INTELLIGENCE доступен в PRO. Базовый игровой оверлей остаётся бесплатным.")\n            return\n'
    if live_guard.strip() not in app_source:
        if live_anchor not in app_source:
            raise SystemExit("Stage 44 live player gate anchor missing")
        app_source = app_source.replace(live_anchor, live_guard + live_anchor, 1)


    scan_anchor = "    def scan_enemy_pick_region(self):\n"
    scan_guard = '        if not self.license_manager.allows("advanced_enemy_intelligence"):\n            if hasattr(self, "screen_pick_status"): self.screen_pick_status.setText("Распознавание пиков доступно в PRO.")\n            return\n'
    if scan_guard.strip() not in app_source:
        if scan_anchor not in app_source:
            raise SystemExit("Stage 44 enemy scan gate anchor missing")
        app_source = app_source.replace(scan_anchor, scan_anchor + scan_guard, 1)


    page_enemy_anchor = '        self.enemy_live_result.setPlainText(format_live_enemy_intelligence(getattr(self, "_gep_live_match", {})))\n'
    page_enemy_replacement = '''        if self.license_manager.allows("advanced_enemy_intelligence"):
            self.enemy_live_result.setPlainText(format_live_enemy_intelligence(getattr(self, "_gep_live_match", {})))
        else:
            self.enemy_live_result.setPlainText("LIVE ENEMY INTELLIGENCE доступен в PRO. Базовые функции Dota 2 остаются доступны в FREE.")
'''
    if page_enemy_anchor in app_source:
        app_source = app_source.replace(page_enemy_anchor, page_enemy_replacement, 1)

    enemy_anchor = '''        if live_enemy_view is not None:
            live_enemy_view.setPlainText(format_live_enemy_intelligence(snapshot))
'''
    enemy_guard = '''        if live_enemy_view is not None:
            if self.license_manager.allows("advanced_enemy_intelligence"):
                live_enemy_view.setPlainText(format_live_enemy_intelligence(snapshot))
            else:
                live_enemy_view.setPlainText("LIVE ENEMY INTELLIGENCE доступен в PRO. Подтверждённые события GEP не используются для платной аналитики в FREE.")
'''
    if enemy_anchor in app_source:
        app_source = app_source.replace(enemy_anchor, enemy_guard, 1)
    app_path.write_text(app_source, encoding="utf-8")

    app_path.write_text(app_source, encoding="utf-8")

print("Stage 44 subscription lifecycle module, tests and documentation generated.")
