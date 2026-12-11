"""Mark the pre-server Ed25519 verification key as a non-production placeholder."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent

module = ROOT / "intelligence_engine/license_manager.py"
source = module.read_text(encoding="utf-8")
source = source.replace('"prod-2026-01":', '"bootstrap-placeholder-2026-01":')
source = source.replace(
    "# Public key only. The corresponding private key is deliberately not stored in\n"
    "# the client, repository, workflow, or build artifacts. The backend/KMS team must\n"
    "# provision its signing key and rotate this key id as part of Stage 40.\n",
    "# Bootstrap placeholder only; this key id is NOT production-ready.\n"
    "# Its matching private key was not retained, and no commercial token can be issued\n"
    "# with it. Stage 40 must generate a fresh pair, protect its private key in KMS/HSM,\n"
    "# and replace this public key before the server issues any paid licenses.\n",
)
if '"bootstrap-placeholder-2026-01":' not in source:
    raise SystemExit("Stage 39 public-key placeholder patch failed")
module.write_text(source, encoding="utf-8")

tests = ROOT / "tests/test_license_manager_stage39.py"
test_source = tests.read_text(encoding="utf-8")
test_source = test_source.replace(
    "    LicenseManager, MAX_OFFLINE_GRACE_SECONDS, build_token_for_test,\n",
    "    LicenseManager, MAX_OFFLINE_GRACE_SECONDS, TRUSTED_PUBLIC_KEYS, build_token_for_test,\n",
)
if "def test_embedded_key_is_explicitly_nonproduction_until_stage40" not in test_source:
    test_source += (
        "\n\ndef test_embedded_key_is_explicitly_nonproduction_until_stage40():\n"
        "    assert list(TRUSTED_PUBLIC_KEYS) == [\"bootstrap-placeholder-2026-01\"]\n"
    )
tests.write_text(test_source, encoding="utf-8")

for filename in ("SECURITY_MODEL_RU.md", "README_RU.md"):
    path = ROOT / filename
    text = path.read_text(encoding="utf-8")
    text = text.replace("prod-2026-01", "bootstrap-placeholder-2026-01")
    if filename == "SECURITY_MODEL_RU.md":
        text = text.replace(
            "Открытый ключ `bootstrap-placeholder-2026-01` не раскрывает приватный signing key; backend должен закрепить private key в KMS/HSM и сверить public key перед запуском.",
            "`bootstrap-placeholder-2026-01` — технический placeholder без сохранённого приватного ключа. До коммерческой выдачи лицензий Stage 40 должен создать новую пару ключей, хранить приватный ключ в KMS/HSM и заменить открытый ключ в клиенте.",
        )
    path.write_text(text, encoding="utf-8")

changelog = ROOT / "CHANGELOG_STAGE39_PRO_LICENSE_FOUNDATION_RU.md"
changelog.write_text(
    "# Stage 39 — основа лицензирования PRO / PRO+\n\n"
    "- Добавлен формат подписанного токена `d2pa1` на Ed25519 и проверка подписи, тарифа, срока, устройства, отката системного времени и ограниченного 72-часового offline grace.\n"
    "- Добавлена матрица функций FREE / PRO / PRO+ и локальная панель просмотра/вставки подписанного токена в настройках.\n"
    "- Кэш токена и случайный ID установки сохраняются через secure_storage; на Windows используется DPAPI текущего пользователя.\n"
    "- Локальное редактирование `tier` / `is_pro` не повышает тариф.\n\n"
    "## Ограничения перед коммерческим запуском\n"
    "- Встроенный `bootstrap-placeholder-2026-01` является нерабочим производственным ключом: его соответствующий приватный ключ не сохранён. Stage 40 должен создать новую пару, хранить приватный ключ только в KMS/HSM и обновить открытый ключ клиента до выдачи платных токенов.\n"
    "- Сервер выдачи/отзыва, онлайн-активация, перенос устройства, feature gates в платных модулях и API-защита ещё не подключены.\n"
    "- Stage 39 — клиентская криптографическая основа, а не готовая коммерческая система лицензирования.\n",
    encoding="utf-8",
)
print("Stage 39 public key explicitly marked as a non-production placeholder.")
