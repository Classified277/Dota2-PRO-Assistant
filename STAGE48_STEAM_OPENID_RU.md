# Stage 48 — Steam OpenID 2.0 verification

## Реализовано
- Генератор входа использует только официальный endpoint Steam Community OpenID.
- Проверяются HTTPS callback, realm, одноразовый state, OpenID mode, endpoint, return_to, claimed_id и identity.
- SteamID извлекается только из числового Steam OpenID URL.
- Проверяется обязательный набор подписанных полей, подпись подтверждается серверным check_authentication запросом через внедряемый транспорт.
- Проверяется время response_nonce; одноразовый nonce сохраняется в SQLite/PostgreSQL и не может быть использован повторно.
- Никакие Steam-пароли, API-ключи или cookies Steam не запрашиваются и не хранятся.

## Ограничения
На этом этапе реализован и протестирован протокольный слой. HTTP-маршруты login/callback, безопасные cookies и подключение AccountStore к интерфейсу личного кабинета будут добавлены Stage 49. До интеграции endpoint входа не включён.
