"""Apply Stage 31 Steam Overview synchronization patch before Windows packaging."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def replace_once(path: Path, old: str, new: str, description: str) -> None:
    source = path.read_text(encoding="utf-8")
    if new in source:
        return
    if old not in source:
        raise SystemExit(f"Stage 31 patch anchor missing in {path.name}: {description}")
    path.write_text(source.replace(old, new, 1), encoding="utf-8")


app = ROOT / "app.py"
replace_once(
    app,
    "from steam_autoconnect import find_local_steam_account_id",
    "from steam_autoconnect import find_local_steam_account_id, format_verified_steam_profile_label",
    "Steam helper import",
)
replace_once(
    app,
    """            self.stack.addWidget(self.pages[name])

    def shell(self, title, desc):""",
    """            self.stack.addWidget(self.pages[name])
        self._sync_steam_dashboard_state()

    def _sync_steam_dashboard_state(self):
        \"\"\"Keep the Overview Steam badge synchronized with verified OpenID identity.\"\"\"
        label = getattr(self, "dashboard_profile", None)
        if label is None:
            return
        label.setText(format_verified_steam_profile_label(self._verified_steam_id64))

    def shell(self, title, desc):""",
    "Overview state sync method",
)
replace_once(
    app,
    """        self._verified_steam_id64 = steam_id64
        self._steam_openid_login = None""",
    """        self._verified_steam_id64 = steam_id64
        self._sync_steam_dashboard_state()
        self._steam_openid_login = None""",
    "Successful Steam login refresh",
)
replace_once(
    app,
    """        self._verified_steam_id64 = None
        previous_account_id = (int(previous_id) - 76561197960265728) if previous_id else None""",
    """        self._verified_steam_id64 = None
        self._sync_steam_dashboard_state()
        previous_account_id = (int(previous_id) - 76561197960265728) if previous_id else None""",
    "Steam disconnect refresh",
)

steam = ROOT / "steam_autoconnect.py"
replace_once(
    steam,
    "STEAM64_BASE = 76561197960265728\n\n",
    """STEAM64_BASE = 76561197960265728


def format_verified_steam_profile_label(steam_id64: str | int | None) -> str:
    \"\"\"Format Overview status only from a validated Steam identity.\"\"\"
    account_id = steam64_to_account_id(steam_id64) if steam_id64 is not None else None
    if account_id is None:
        return "Steam-профиль не подключён"
    return f"Steam подключён · Steam32: {account_id}"


""",
    "Steam status formatter",
)

test = ROOT / "tests" / "test_steam_autoconnect.py"
replace_once(
    test,
    "from steam_autoconnect import parse_recent_account_id, steam64_to_account_id",
    """from steam_autoconnect import (
    parse_recent_account_id,
    steam64_to_account_id,
    format_verified_steam_profile_label,
)""",
    "Regression test imports",
)
replace_once(
    test,
    """    def test_invalid_steam64_is_rejected(self):""",
    """    def test_dashboard_label_requires_valid_verified_identity(self):
        self.assertEqual(format_verified_steam_profile_label(None), "Steam-профиль не подключён")
        self.assertEqual(format_verified_steam_profile_label("invalid"), "Steam-профиль не подключён")
        self.assertEqual(
            format_verified_steam_profile_label("76561198000000002"),
            "Steam подключён · Steam32: 39734274",
        )

    def test_invalid_steam64_is_rejected(self):""",
    "Steam dashboard regression test",
)

changelog = ROOT / "CHANGELOG_STAGE31_STEAM_OVERVIEW_SYNC_RU.md"
if not changelog.exists():
    changelog.write_text("""# Stage 31 — синхронизация статуса Steam в Overview

## Исправлено
- Карточка профиля отражает подтверждённую привязку Steam OpenID.
- После входа и отвязки статус обновляется без перезапуска.
- После пересоздания интерфейса статус восстанавливается из проверенного SteamID64.
- Локальное обнаружение Steam через VDF не выдаётся за подтверждённую авторизацию.

## Проверки
- Добавлен регрессионный тест отсутствующего, некорректного и корректного SteamID64.
- Историческая статистика не подменяется фиктивными значениями.
""", encoding="utf-8")

print("Stage 31 Steam Overview synchronization patch applied.")
