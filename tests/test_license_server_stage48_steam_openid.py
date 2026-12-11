import asyncio
from datetime import datetime, timezone
from urllib.parse import urlsplit, parse_qs
import pytest
from license_server.steam_openid import (
    build_steam_login_url, validate_steam_assertion_fields,
    verify_steam_assertion, STEAM_OPENID_ENDPOINT,
)
from license_server.accounts import AccountStore

RETURN = "https://assistant.example.com/v1/auth/steam/callback"
REALM = "https://assistant.example.com/"
STATE = "s" * 48
NOW = 2_000_000_000

def make_params(now=NOW, state=STATE):
    stamp = datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    claimed = "https://steamcommunity.com/openid/id/76561198000000000"
    return {
        "openid.mode": "id_res",
        "openid.op_endpoint": STEAM_OPENID_ENDPOINT,
        "openid.return_to": RETURN + "?state=" + state,
        "openid.realm": REALM,
        "openid.claimed_id": claimed,
        "openid.identity": claimed,
        "openid.response_nonce": stamp + "nonce-random-suffix",
        "openid.signed": "op_endpoint,claimed_id,identity,return_to,response_nonce,assoc_handle",
        "openid.sig": "signature",
        "openid.assoc_handle": "handle",
    }

def test_login_url_uses_official_steam_openid_endpoint():
    url = build_steam_login_url(RETURN, REALM, STATE)
    parsed = urlsplit(url)
    query = parse_qs(parsed.query)
    assert parsed.scheme == "https" and parsed.netloc == "steamcommunity.com"
    assert parsed.path == "/openid/login"
    assert query["openid.mode"] == ["checkid_setup"]
    assert query["openid.return_to"] == [RETURN + "?state=" + STATE]

def test_valid_assertion_extracts_only_numeric_steam_id():
    steam_id, nonce, _ = validate_steam_assertion_fields(
        make_params(), state_cookie=STATE, return_url=RETURN, realm=REALM, now=NOW)
    assert steam_id == "76561198000000000"
    assert nonce.endswith("nonce-random-suffix")

def test_assertion_rejects_state_identity_endpoint_and_stale_nonce():
    with pytest.raises(PermissionError, match="state"):
        validate_steam_assertion_fields(make_params(), state_cookie="x"*48,
                                        return_url=RETURN, realm=REALM, now=NOW)
    bad = make_params(); bad["openid.identity"] = "https://steamcommunity.com/openid/id/123456"
    with pytest.raises(PermissionError, match="identity"):
        validate_steam_assertion_fields(bad, state_cookie=STATE, return_url=RETURN, realm=REALM, now=NOW)
    bad = make_params(); bad["openid.op_endpoint"] = "https://evil.example/login"
    with pytest.raises(PermissionError, match="endpoint"):
        validate_steam_assertion_fields(bad, state_cookie=STATE, return_url=RETURN, realm=REALM, now=NOW)
    with pytest.raises(PermissionError, match="stale"):
        validate_steam_assertion_fields(make_params(now=NOW-1000), state_cookie=STATE,
                                        return_url=RETURN, realm=REALM, now=NOW)

def test_remote_signature_check_and_nonce_claim_are_required():
    params = make_params()
    seen = {}
    async def remote(form):
        seen.update(form)
        return "ns:http://specs.openid.net/auth/2.0\nis_valid:true\n"
    claims = []
    def claim(nonce, now):
        claims.append((nonce, now))
        return True
    steam_id = asyncio.run(verify_steam_assertion(
        params, state_cookie=STATE, return_url=RETURN, realm=REALM,
        now=NOW, verify_remote=remote, claim_nonce=claim))
    assert steam_id == "76561198000000000"
    assert seen["openid.mode"] == "check_authentication"
    assert len(claims) == 1

def test_remote_failure_and_replayed_nonce_are_rejected():
    async def invalid(_form): return "is_valid:false"
    with pytest.raises(PermissionError, match="signature"):
        asyncio.run(verify_steam_assertion(make_params(), state_cookie=STATE,
            return_url=RETURN, realm=REALM, now=NOW, verify_remote=invalid))
    async def valid(_form): return "is_valid:true"
    with pytest.raises(PermissionError, match="already used"):
        asyncio.run(verify_steam_assertion(make_params(), state_cookie=STATE,
            return_url=RETURN, realm=REALM, now=NOW, verify_remote=valid,
            claim_nonce=lambda nonce, now: False))

def test_nonce_claim_is_one_time_in_sqlite(tmp_path):
    store = AccountStore(sqlite_path=str(tmp_path / "accounts.sqlite3"))
    store.initialize()
    nonce = make_params()["openid.response_nonce"]
    assert store.claim_openid_nonce(nonce, NOW)
    assert not store.claim_openid_nonce(nonce, NOW + 1)
