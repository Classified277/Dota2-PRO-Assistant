"""Stage 48: strict Steam OpenID 2.0 assertion verification and nonce replay guard."""
from pathlib import Path
ROOT = Path(__file__).resolve().parent
module = r'''"""Steam OpenID 2.0 validation. No Steam passwords or API keys are used."""
from __future__ import annotations
from datetime import datetime, timezone
from urllib.parse import urlencode, urlsplit, urlunsplit, parse_qs
import re

STEAM_OPENID_ENDPOINT = "https://steamcommunity.com/openid/login"
STEAM_ID_PATTERN = re.compile(r"^https://steamcommunity\.com/openid/id/([0-9]{5,20})$")

def _secure_url(value: str, *, allow_local_http: bool = False):
    parsed = urlsplit(value)
    local = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    if not parsed.netloc or parsed.username or parsed.password or parsed.fragment:
        raise ValueError("invalid OpenID URL")
    if parsed.scheme != "https" and not (allow_local_http and local and parsed.scheme == "http"):
        raise ValueError("Steam OpenID requires HTTPS")
    return parsed

def build_steam_login_url(return_url: str, realm: str, state: str) -> str:
    callback = _secure_url(return_url, allow_local_http=True)
    origin = f"{callback.scheme}://{callback.netloc}/"
    realm_parts = _secure_url(realm, allow_local_http=True)
    if realm != origin or callback.query:
        raise ValueError("OpenID realm must be the callback origin and return URL must not contain a query")
    if not isinstance(state, str) or not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", state):
        raise ValueError("invalid OpenID state")
    return_to = return_url + "?" + urlencode({"state": state})
    params = {
        "openid.ns": "http://specs.openid.net/auth/2.0",
        "openid.mode": "checkid_setup",
        "openid.return_to": return_to,
        "openid.realm": realm,
        "openid.identity": "http://specs.openid.net/auth/2.0/identifier_select",
        "openid.claimed_id": "http://specs.openid.net/auth/2.0/identifier_select",
    }
    return STEAM_OPENID_ENDPOINT + "?" + urlencode(params)

def validate_steam_assertion_fields(params, *, state_cookie: str, return_url: str,
                                    realm: str, now: int, tolerance_seconds: int = 300):
    values = {str(k): str(v) for k, v in params.items()}
    if values.get("openid.mode") != "id_res":
        raise PermissionError("Steam OpenID response mode is invalid")
    if values.get("openid.op_endpoint") != STEAM_OPENID_ENDPOINT:
        raise PermissionError("Steam OpenID endpoint is invalid")
    if not isinstance(state_cookie, str) or not state_cookie:
        raise PermissionError("Steam OpenID state cookie is missing")
    returned = urlsplit(values.get("openid.return_to", ""))
    expected = urlsplit(return_url)
    query = parse_qs(returned.query, strict_parsing=True)
    if (returned.scheme, returned.netloc, returned.path) != (expected.scheme, expected.netloc, expected.path):
        raise PermissionError("Steam OpenID return URL mismatch")
    if query.get("state") != [state_cookie] or values.get("openid.realm") != realm:
        raise PermissionError("Steam OpenID state or realm mismatch")
    claimed = values.get("openid.claimed_id", "")
    identity = values.get("openid.identity", "")
    match = STEAM_ID_PATTERN.fullmatch(claimed)
    if not match or identity != claimed:
        raise PermissionError("Steam OpenID identity is invalid")
    required_signed = {"op_endpoint", "claimed_id", "identity", "return_to", "response_nonce", "assoc_handle"}
    signed = set(values.get("openid.signed", "").split(","))
    if not required_signed.issubset(signed) or not values.get("openid.sig") or not values.get("openid.assoc_handle"):
        raise PermissionError("Steam OpenID signature fields are incomplete")
    nonce = values.get("openid.response_nonce", "")
    if len(nonce) < 21:
        raise PermissionError("Steam OpenID nonce is invalid")
    try:
        nonce_time = datetime.strptime(nonce[:20], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
    except ValueError as exc:
        raise PermissionError("Steam OpenID nonce timestamp is invalid") from exc
    if type(now) is not int or abs(now - int(nonce_time)) > tolerance_seconds:
        raise PermissionError("Steam OpenID nonce is stale")
    return match.group(1), nonce, values

async def verify_steam_assertion(params, *, state_cookie: str, return_url: str,
                                 realm: str, now: int, verify_remote,
                                 claim_nonce=None, tolerance_seconds: int = 300):
    steam_id, nonce, values = validate_steam_assertion_fields(
        params, state_cookie=state_cookie, return_url=return_url,
        realm=realm, now=now, tolerance_seconds=tolerance_seconds)
    verification = dict(values)
    verification["openid.mode"] = "check_authentication"
    result = await verify_remote(verification)
    if result is not True and "is_valid:true" not in str(result).replace(" ", "").lower():
        raise PermissionError("Steam OpenID signature verification failed")
    if claim_nonce is not None and not claim_nonce(nonce, now):
        raise PermissionError("Steam OpenID assertion nonce was already used")
    return steam_id
'''
p = ROOT / "license_server" / "steam_openid.py"
p.write_text(module, encoding="utf-8")

# Add a persistent one-time nonce claim to the Stage 47 account store.
store = ROOT / "license_server" / "accounts.py"
s = store.read_text(encoding="utf-8")
sqlite_anchor = '''                db.execute("CREATE INDEX IF NOT EXISTS account_sessions_account_idx ON account_sessions(account_id,expires_at)")
'''
sqlite_add = sqlite_anchor + '''                db.execute("""CREATE TABLE IF NOT EXISTS steam_openid_nonces (
                    nonce TEXT PRIMARY KEY, claimed_at INTEGER NOT NULL)""")
'''
if "steam_openid_nonces" not in s:
    if sqlite_anchor not in s: raise SystemExit("Stage 48 SQLite nonce table anchor missing")
    s = s.replace(sqlite_anchor, sqlite_add, 1)
method = '''
    def claim_openid_nonce(self, nonce: str, now: int) -> bool:
        if not isinstance(nonce, str) or not 21 <= len(nonce) <= 256 or type(now) is not int:
            return False
        if self.sqlite_path:
            with sqlite3.connect(self.sqlite_path, timeout=10) as db:
                db.execute("DELETE FROM steam_openid_nonces WHERE claimed_at < ?", (now - 600,))
                cur = db.execute("INSERT INTO steam_openid_nonces(nonce,claimed_at) VALUES(?,?) ON CONFLICT(nonce) DO NOTHING",
                                 (nonce, now))
                return cur.rowcount == 1
        with self._connect_pg() as db:
            with db.transaction():
                db.execute("DELETE FROM steam_openid_nonces WHERE claimed_at < %s", (now - 600,))
                row = db.execute("INSERT INTO steam_openid_nonces(nonce,claimed_at) VALUES(%s,%s) ON CONFLICT(nonce) DO NOTHING RETURNING nonce",
                                 (nonce, now)).fetchone()
                return row is not None
'''
if "def claim_openid_nonce" not in s:
    s = s.rstrip() + "\n" + method
store.write_text(s, encoding="utf-8")

migration = ROOT / "license_server" / "migrations" / "0013_steam_openid_nonce_guard.sql"
if not migration.exists():
    migration.write_text("CREATE TABLE steam_openid_nonces (nonce TEXT PRIMARY KEY, claimed_at BIGINT NOT NULL);\n", encoding="utf-8")
print("Stage 48 Steam OpenID verifier and nonce guard generated.")
