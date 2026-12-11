import pytest
from license_server.app import create_app
from license_server.config import LicenseServerSettings

def make_settings(tmp_path):
    return LicenseServerSettings(
        database_path=str(tmp_path / "api.sqlite3"), signing_key_id="stage49-test",
        signing_private_key=b"k" * 32, key_pepper=b"p" * 32,
        admin_token="a" * 32,
    )

def clear_steam_env(monkeypatch):
    for key in ("LICENSE_STEAM_OPENID_RETURN_URL", "LICENSE_STEAM_OPENID_REALM",
                "LICENSE_ACCOUNT_PORTAL_RETURN_URL", "LICENSE_ACCOUNT_SESSION_TTL",
                "LICENSE_SERVER_DATABASE_URL", "LICENSE_PAYMENT_WEBHOOK_SECRET"):
        monkeypatch.delenv(key, raising=False)

def test_steam_login_routes_are_disabled_by_default(tmp_path, monkeypatch):
    clear_steam_env(monkeypatch)
    app = create_app(make_settings(tmp_path))
    paths = {getattr(route, "path", None) for route in app.routes}
    assert "/v1/auth/steam/login" not in paths
    assert "/v1/auth/steam/callback" not in paths
    assert "/v1/auth/session" not in paths
    import asyncio
    from license_server.service import ServiceError
    handler = app.exception_handlers[ServiceError]
    response = asyncio.run(handler(None, ServiceError(401, "test_error", "test")))
    assert response.status_code == 401

def test_steam_login_routes_enable_only_with_complete_https_config(tmp_path, monkeypatch):
    clear_steam_env(monkeypatch)
    monkeypatch.setenv("LICENSE_STEAM_OPENID_RETURN_URL",
                       "https://assistant.example.com/v1/auth/steam/callback")
    monkeypatch.setenv("LICENSE_STEAM_OPENID_REALM", "https://assistant.example.com/")
    app = create_app(make_settings(tmp_path))
    paths = {getattr(route, "path", None) for route in app.routes}
    assert {"/v1/auth/steam/login", "/v1/auth/steam/callback",
            "/v1/auth/session", "/v1/auth/logout"}.issubset(paths)
    assert app.state.account_store is not None
    assert app.state.account_session_ttl == 86400

def test_partial_or_cross_origin_steam_config_fails_closed(tmp_path, monkeypatch):
    clear_steam_env(monkeypatch)
    monkeypatch.setenv("LICENSE_STEAM_OPENID_RETURN_URL",
                       "https://assistant.example.com/v1/auth/steam/callback")
    with pytest.raises(RuntimeError, match="both"):
        create_app(make_settings(tmp_path))
    monkeypatch.setenv("LICENSE_STEAM_OPENID_REALM", "https://attacker.example/")
    with pytest.raises(RuntimeError, match="origin"):
        create_app(make_settings(tmp_path))

def test_custom_session_lifetime_is_bounded(tmp_path, monkeypatch):
    clear_steam_env(monkeypatch)
    monkeypatch.setenv("LICENSE_STEAM_OPENID_RETURN_URL",
                       "https://assistant.example.com/v1/auth/steam/callback")
    monkeypatch.setenv("LICENSE_STEAM_OPENID_REALM", "https://assistant.example.com/")
    monkeypatch.setenv("LICENSE_ACCOUNT_SESSION_TTL", "60")
    with pytest.raises(RuntimeError, match="between"):
        create_app(make_settings(tmp_path))
