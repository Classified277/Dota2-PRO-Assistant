"""Stage 50: authenticated account overview, subscription and license APIs."""
from pathlib import Path
ROOT = Path(__file__).resolve().parent

portal = r'''"""Safe account-facing projection; never returns key hashes or license secrets."""
from __future__ import annotations
from .subscriptions import Subscription, feature_tier, effective_status

def build_account_overview(account_id: str, subscription: Subscription | None,
                           license_record: dict | None, now: int) -> dict:
    if not isinstance(account_id, str) or not account_id or type(now) is not int:
        raise ValueError("invalid account overview input")
    effective = feature_tier(subscription, now)
    if subscription and (not subscription.license_id or not license_record):
        effective = "free"
    if subscription and license_record and license_record.get("tier") != subscription.tier:
        effective = "free"
    if not subscription:
        effective = "free"
    license_view = None
    if license_record:
        status = str(license_record.get("status", "invalid"))
        expires_at = int(license_record.get("expires_at", 0))
        if status != "active" or now >= expires_at:
            effective = "free"
        license_view = {
            "license_id": str(license_record.get("license_id", "")),
            "tier": str(license_record.get("tier", "free")),
            "status": status,
            "expires_at": expires_at,
            "max_devices": int(license_record.get("max_devices", 0)),
            "created_at": int(license_record.get("created_at", 0)),
        }
    subscription_view = None
    if subscription:
        subscription_view = {
            "tier": subscription.tier,
            "status": effective_status(subscription, now).value,
            "expires_at": subscription.expires_at,
            "subscription_id": subscription.subscription_id or None,
            "license_id": subscription.license_id or None,
        }
    return {
        "account_id": account_id,
        "effective_tier": effective,
        "subscription": subscription_view,
        "license": license_view,
    }
'''
(ROOT / "license_server" / "account_portal.py").write_text(portal, encoding="utf-8")

# Add revocation of other sessions without invalidating the current cookie.
accounts = ROOT / "license_server" / "accounts.py"
s = accounts.read_text(encoding="utf-8")
method = '''
    def revoke_other_sessions(self, account_id: str, current_token: str, now: int) -> int:
        if not isinstance(account_id, str) or not account_id or not isinstance(current_token, str) or type(now) is not int:
            raise ValueError("invalid session revocation parameters")
        digest = hashlib.sha256(current_token.encode("utf-8")).hexdigest()
        if self.sqlite_path:
            with sqlite3.connect(self.sqlite_path, timeout=10) as db:
                cur = db.execute("""UPDATE account_sessions SET revoked_at=?
                    WHERE account_id=? AND session_hash<>? AND revoked_at IS NULL""",
                    (now, account_id, digest))
                return cur.rowcount
        with self._connect_pg() as db:
            with db.transaction():
                cur = db.execute("""UPDATE account_sessions SET revoked_at=%s
                    WHERE account_id=%s AND session_hash<>%s AND revoked_at IS NULL""",
                    (now, account_id, digest))
                return cur.rowcount
'''
if "def revoke_other_sessions" not in s:
    s = s.rstrip() + "\n" + method
accounts.write_text(s, encoding="utf-8")

api_path = ROOT / "license_server" / "app.py"
api = api_path.read_text(encoding="utf-8")
service_import = "from license_server.accounts import AccountStore\n"
if "from license_server.account_portal import build_account_overview" not in api:
    if service_import not in api: raise SystemExit("Stage 50 account portal import anchor missing")
    api = api.replace(service_import, service_import +
        "from license_server.subscription_store import SubscriptionStore\n"
        "from license_server.account_portal import build_account_overview\n", 1)

routes = r'''
        if database_url:
            subscription_store = SubscriptionStore(database_url=database_url)
        else:
            subscription_store = SubscriptionStore(sqlite_path=service.settings.database_path)
        subscription_store.initialize()
        app.state.subscription_store = subscription_store

        def _account_overview_data(account_id):
            now = int(service.clock())
            subscription = subscription_store.get(account_id)
            license_record = None
            if subscription and subscription.license_id:
                getter = getattr(service.store, "get_license", None)
                if callable(getter):
                    license_record = getter(subscription.license_id)
            return build_account_overview(account_id, subscription, license_record, now)

        @app.get("/v1/account/overview", include_in_schema=False)
        async def account_overview(request: Request):
            account_id = _authenticated_account(request)
            response = JSONResponse(_account_overview_data(account_id))
            response.headers["Cache-Control"] = "no-store"
            return response

        @app.get("/v1/account/subscription", include_in_schema=False)
        async def account_subscription(request: Request):
            account_id = _authenticated_account(request)
            response = JSONResponse(_account_overview_data(account_id)["subscription"])
            response.headers["Cache-Control"] = "no-store"
            return response

        @app.get("/v1/account/license", include_in_schema=False)
        async def account_license(request: Request):
            account_id = _authenticated_account(request)
            response = JSONResponse(_account_overview_data(account_id)["license"])
            response.headers["Cache-Control"] = "no-store"
            return response

        @app.post("/v1/account/sessions/revoke-others", include_in_schema=False)
        async def revoke_other_account_sessions(request: Request):
            account_id = _authenticated_account(request)
            token = request.cookies.get("d2pa_session", "")
            revoked = account_store.revoke_other_sessions(account_id, token, int(service.clock()))
            response = JSONResponse({"revoked_sessions": revoked})
            response.headers["Cache-Control"] = "no-store"
            return response

        @app.post("/v1/account/sessions/revoke-all", include_in_schema=False)
        async def revoke_all_account_sessions(request: Request):
            account_id = _authenticated_account(request)
            revoked = account_store.revoke_all(account_id, int(service.clock()))
            response = JSONResponse({"revoked_sessions": revoked})
            response.delete_cookie("d2pa_session", path="/v1", secure=steam_secure_cookie,
                                   httponly=True, samesite="lax")
            response.headers["Cache-Control"] = "no-store"
            return response
'''
if "/v1/account/overview" not in api:
    marker = "    return app\n"
    pos = api.rfind(marker)
    if pos < 0: raise SystemExit("Stage 50 FastAPI return anchor missing")
    api = api[:pos] + routes + "\n" + api[pos:]
api_path.write_text(api, encoding="utf-8")

(ROOT / "STAGE50_ACCOUNT_PORTAL_API_RU.md").write_text("""# Stage 50 — личный кабинет и self-service API

- GET /v1/account/overview: эффективный тариф, подписка и безопасная сводка лицензии.
- GET /v1/account/subscription и GET /v1/account/license: отдельные представления тех же данных.
- POST /v1/account/sessions/revoke-others: завершает остальные сессии, сохраняя текущую.
- POST /v1/account/sessions/revoke-all: отзывает все сессии и удаляет cookie текущей.
- Все маршруты требуют действующую Steam-сессию и возвращают Cache-Control: no-store.
- Ответ лицензии содержит только идентификатор, тариф, статус, срок, лимит устройств и дату создания. Ключ, key_hash, device IDs и внутренние заметки не раскрываются.
- Истёкшая или отозванная лицензия даёт effective_tier=free; запись подписки и данные пользователя сохраняются.

Автоматическое списание/отмена у платёжного провайдера не имитируется. Фактическую отмену рекуррентного платежа можно включить только после подключения и проверки выбранного провайдера.
""", encoding="utf-8")
print("Stage 50 account portal API applied.")
