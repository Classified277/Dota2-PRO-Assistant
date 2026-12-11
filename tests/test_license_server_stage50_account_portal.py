import os
import pytest
from license_server.account_portal import build_account_overview
from license_server.subscriptions import Subscription, SubscriptionStatus
from license_server.accounts import AccountStore

def test_account_overview_returns_only_safe_license_fields():
    sub = Subscription("pro_plus", SubscriptionStatus.ACTIVE, 5000, "sub-1", "lic-1")
    license_record = {
        "license_id": "lic-1", "tier": "pro_plus", "status": "active",
        "expires_at": 5000, "max_devices": 2, "created_at": 100,
        "key_hash": "must-not-leak", "notes": "private admin note",
    }
    result = build_account_overview("steam:76561198000000000", sub, license_record, 1000)
    assert result["effective_tier"] == "pro_plus"
    assert result["license"]["license_id"] == "lic-1"
    assert "key_hash" not in result["license"] and "notes" not in result["license"]

def test_expired_or_revoked_license_falls_back_to_free_without_deleting_subscription():
    sub = Subscription("pro", SubscriptionStatus.ACTIVE, 5000, "sub-1", "lic-1")
    expired = {"license_id":"lic-1","tier":"pro","status":"active","expires_at":999}
    result = build_account_overview("steam:76561198000000000", sub, expired, 1000)
    assert result["effective_tier"] == "free"
    assert result["subscription"]["tier"] == "pro"
    revoked = {"license_id":"lic-1","tier":"pro","status":"revoked","expires_at":5000}
    assert build_account_overview("steam:76561198000000000", sub, revoked, 1000)["effective_tier"] == "free"

def test_missing_or_mismatched_license_link_fails_closed():
    sub = Subscription("pro", SubscriptionStatus.ACTIVE, 5000, "sub-1", "")
    assert build_account_overview("steam:76561198000000000", sub, None, 1000)["effective_tier"] == "free"
    linked = Subscription("pro", SubscriptionStatus.ACTIVE, 5000, "sub-1", "lic-1")
    assert build_account_overview("steam:76561198000000000", linked, None, 1000)["effective_tier"] == "free"
    mismatched = {"license_id":"lic-1","tier":"pro_plus","status":"active","expires_at":5000}
    assert build_account_overview("steam:76561198000000000", linked, mismatched, 1000)["effective_tier"] == "free"

def test_revoke_other_sessions_keeps_current_token_valid(tmp_path):
    store = AccountStore(sqlite_path=str(tmp_path / "accounts.sqlite3"))
    store.initialize()
    account = store.create_or_get("steam", "76561198000000000", 100)
    current = store.create_session(account, 100)
    other = store.create_session(account, 100)
    assert store.revoke_other_sessions(account, current, 110) == 1
    assert store.get_session(current, 111) == account
    assert store.get_session(other, 111) is None

def test_account_portal_routes_are_registered_only_with_steam_auth(tmp_path, monkeypatch):
    from license_server.app import create_app
    from license_server.config import LicenseServerSettings
    for key in ("LICENSE_STEAM_OPENID_RETURN_URL","LICENSE_STEAM_OPENID_REALM",
                "LICENSE_ACCOUNT_PORTAL_RETURN_URL","LICENSE_ACCOUNT_SESSION_TTL",
                "LICENSE_SERVER_DATABASE_URL","LICENSE_PAYMENT_WEBHOOK_SECRET"):
        monkeypatch.delenv(key, raising=False)
    settings = LicenseServerSettings(
        database_path=str(tmp_path/"api.sqlite3"), signing_key_id="stage50-test",
        signing_private_key=b"k"*32, key_pepper=b"p"*32, admin_token="a"*32)
    app = create_app(settings)
    paths = {getattr(route,"path",None) for route in app.routes}
    assert "/v1/account/overview" not in paths
    monkeypatch.setenv("LICENSE_STEAM_OPENID_RETURN_URL",
                       "https://assistant.example.com/v1/auth/steam/callback")
    monkeypatch.setenv("LICENSE_STEAM_OPENID_REALM", "https://assistant.example.com/")
    app = create_app(settings)
    paths = {getattr(route,"path",None) for route in app.routes}
    assert {"/v1/account/overview","/v1/account/subscription","/v1/account/license",
            "/v1/account/sessions/revoke-others","/v1/account/sessions/revoke-all"}.issubset(paths)
    assert app.state.subscription_store is not None
