"""Stage 49: expose secure Steam OpenID login/logout and session introspection routes."""
from pathlib import Path
ROOT = Path(__file__).resolve().parent

# Do not forward the local CSRF state parameter to Steam's check_authentication endpoint.
openid = ROOT / "license_server" / "steam_openid.py"
s = openid.read_text(encoding="utf-8")
s = s.replace("    verification = dict(values)\n",
              '    verification = {key: value for key, value in values.items() if key.startswith("openid.")}\n', 1)
openid.write_text(s, encoding="utf-8")

api_path = ROOT / "license_server" / "app.py"
api = api_path.read_text(encoding="utf-8")
service_import = "from license_server.subscription_service import SubscriptionLifecycleService\n"
extra_imports = (
    "from license_server.accounts import AccountStore\n"
    "from license_server.steam_openid import build_steam_login_url, verify_steam_assertion, STEAM_OPENID_ENDPOINT\n"
)
if "from license_server.accounts import AccountStore" not in api:
    if service_import not in api:
        raise SystemExit("Stage 49 account API import anchor missing")
    api = api.replace(service_import, service_import + extra_imports, 1)

route_code = r'''
    steam_return_url = os.getenv("LICENSE_STEAM_OPENID_RETURN_URL", "").strip()
    steam_realm = os.getenv("LICENSE_STEAM_OPENID_REALM", "").strip()
    if bool(steam_return_url) != bool(steam_realm):
        raise RuntimeError("Configure both LICENSE_STEAM_OPENID_RETURN_URL and LICENSE_STEAM_OPENID_REALM")
    if steam_return_url and steam_realm:
        from urllib.parse import urlsplit
        from fastapi.responses import JSONResponse, RedirectResponse
        callback_parts = urlsplit(steam_return_url)
        realm_expected = f"{callback_parts.scheme}://{callback_parts.netloc}/"
        if steam_realm != realm_expected:
            raise RuntimeError("LICENSE_STEAM_OPENID_REALM must exactly match the callback origin")
        steam_secure_cookie = callback_parts.scheme == "https"
        session_ttl = int(os.getenv("LICENSE_ACCOUNT_SESSION_TTL", "86400"))
        if not 300 <= session_ttl <= 30 * 86400:
            raise RuntimeError("LICENSE_ACCOUNT_SESSION_TTL must be between 300 and 2592000 seconds")
        portal_return = os.getenv("LICENSE_ACCOUNT_PORTAL_RETURN_URL", "").strip()
        if portal_return:
            portal_parts = urlsplit(portal_return)
            if (portal_parts.scheme, portal_parts.netloc) != (callback_parts.scheme, callback_parts.netloc) or portal_parts.username or portal_parts.password or portal_parts.fragment:
                raise RuntimeError("LICENSE_ACCOUNT_PORTAL_RETURN_URL must stay on the Steam callback origin")
        else:
            portal_return = f"{callback_parts.scheme}://{callback_parts.netloc}/account"
        database_url = os.getenv("LICENSE_SERVER_DATABASE_URL", "").strip()
        if database_url:
            account_store = AccountStore(database_url=database_url)
        else:
            account_store = AccountStore(sqlite_path=service.settings.database_path)
        account_store.initialize()
        app.state.account_store = account_store
        app.state.account_session_ttl = session_ttl

        @app.get("/v1/auth/steam/login", include_in_schema=False)
        async def steam_login():
            state = secrets.token_urlsafe(36)
            login_url = build_steam_login_url(steam_return_url, steam_realm, state)
            response = RedirectResponse(login_url, status_code=303)
            response.set_cookie(
                "d2pa_steam_state", state, max_age=600, path="/v1/auth/steam",
                secure=steam_secure_cookie, httponly=True, samesite="lax",
            )
            response.headers["Cache-Control"] = "no-store"
            response.headers["Referrer-Policy"] = "no-referrer"
            return response

        async def _steam_verify_remote(form):
            import asyncio
            from urllib.parse import urlencode
            from urllib.request import Request as UrlRequest, urlopen
            def _post():
                request = UrlRequest(
                    STEAM_OPENID_ENDPOINT,
                    data=urlencode(form).encode("ascii"),
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                    method="POST",
                )
                with urlopen(request, timeout=5) as result:
                    if result.status != 200:
                        raise OSError("Steam OpenID verification returned a non-200 status")
                    return result.read(8192).decode("utf-8", errors="strict")
            return await asyncio.to_thread(_post)

        @app.get("/v1/auth/steam/callback", include_in_schema=False)
        async def steam_callback(request: Request):
            state_cookie = request.cookies.get("d2pa_steam_state", "")
            now = int(service.clock())
            try:
                steam_id = await verify_steam_assertion(
                    dict(request.query_params), state_cookie=state_cookie,
                    return_url=steam_return_url, realm=steam_realm, now=now,
                    verify_remote=_steam_verify_remote,
                    claim_nonce=account_store.claim_openid_nonce,
                )
                account_id = account_store.create_or_get("steam", steam_id, now)
                session_token = account_store.create_session(account_id, now, session_ttl)
            except PermissionError as exc:
                raise ServiceError(401, "steam_auth_failed", "Steam sign-in could not be verified") from exc
            except ValueError as exc:
                raise ServiceError(400, "steam_auth_invalid", "Steam sign-in response was invalid") from exc
            except (OSError, TimeoutError) as exc:
                raise ServiceError(503, "steam_auth_unavailable", "Steam sign-in verification is temporarily unavailable") from exc
            response = RedirectResponse(portal_return, status_code=303)
            response.set_cookie(
                "d2pa_session", session_token, max_age=session_ttl, path="/v1",
                secure=steam_secure_cookie, httponly=True, samesite="lax",
            )
            response.delete_cookie(
                "d2pa_steam_state", path="/v1/auth/steam",
                secure=steam_secure_cookie, httponly=True, samesite="lax",
            )
            response.headers["Cache-Control"] = "no-store"
            response.headers["Referrer-Policy"] = "no-referrer"
            return response

        def _authenticated_account(request: Request):
            token = request.cookies.get("d2pa_session", "")
            account_id = account_store.get_session(token, int(service.clock()))
            if not account_id:
                raise ServiceError(401, "account_session_required", "Sign in with Steam to continue")
            return account_id

        @app.get("/v1/auth/session", include_in_schema=False)
        async def account_session(request: Request):
            account_id = _authenticated_account(request)
            response = JSONResponse({"authenticated": True, "account_id": account_id})
            response.headers["Cache-Control"] = "no-store"
            return response

        @app.post("/v1/auth/logout", include_in_schema=False)
        async def account_logout(request: Request):
            token = request.cookies.get("d2pa_session", "")
            if token:
                account_store.revoke_session(token, int(service.clock()))
            response = JSONResponse({"logged_out": True})
            response.delete_cookie(
                "d2pa_session", path="/v1", secure=steam_secure_cookie,
                httponly=True, samesite="lax",
            )
            response.headers["Cache-Control"] = "no-store"
            return response
'''
if "steam_return_url = os.getenv" not in api:
    marker = "    return app\n"
    pos = api.rfind(marker)
    if pos < 0:
        raise SystemExit("Stage 49 FastAPI return anchor missing")
    api = api[:pos] + route_code + "\n" + api[pos:]
api_path.write_text(api, encoding="utf-8")

doc = ROOT / "STAGE49_STEAM_LOGIN_API_RU.md"
doc.write_text("""# Stage 49 — Steam login API и серверные сессии

- Опциональные маршруты: GET /v1/auth/steam/login, GET /v1/auth/steam/callback, GET /v1/auth/session, POST /v1/auth/logout.
- Вход включается только при одновременной настройке LICENSE_STEAM_OPENID_RETURN_URL и LICENSE_STEAM_OPENID_REALM.
- Callback и realm должны использовать один origin; внешние redirect URL не принимаются.
- CSRF state хранится в HttpOnly/SameSite=Lax cookie с коротким сроком действия.
- Session token — случайный непрозрачный секрет; в базе хранится только его SHA-256. Cookie HttpOnly, SameSite=Lax и Secure при HTTPS.
- Steam OpenID assertion проверяется через официальный check_authentication endpoint; nonce одноразовый.
- Logout отзывает серверную сессию; секрет не возвращается в JSON и URL.

Для production использовать HTTPS, PostgreSQL и обратный прокси с корректно настроенным TLS. Steam password и Steam Web API key не требуются.
""", encoding="utf-8")
print("Stage 49 Steam login routes applied.")
