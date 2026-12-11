"""Apply Stage 33 GEP feature audit to the unpacked Stage 31/32 source."""
from pathlib import Path
import re

root = Path(__file__).resolve().parent

def patch(path, old, new):
    p = root / path
    source = p.read_text(encoding="utf-8")
    if new in source:
        return
    if old not in source:
        raise SystemExit(f"Patch anchor missing in {path}")
    p.write_text(source.replace(old, new, 1), encoding="utf-8")

p = root / "overwolf-prototype/main.js"
source = p.read_text(encoding="utf-8")
source = source.replace('  const requestedFeatures = [\n    "game_state",',
                        '  const requestedFeatures = [\n    "gep_internal", "game_state",', 1)
source = source.replace('    "hero_ability_skilled", "hero_ability_used", "hero_ability_cooldown_changed",\n',
                        '    "hero_ability_skilled", "hero_ability_used", "hero_ability_cooldown_changed",\n    "hero_ability_changed",\n', 1)
source = source.replace('    "hero_item_used", "hero_item_consumed", "hero_item_cooldown_changed",\n',
                        '    "hero_item_used", "hero_item_consumed", "hero_item_cooldown_changed",\n    "hero_item_changed",\n', 1)
p.write_text(source, encoding="utf-8")

patch("app.py", '''        self._overwolf_event_count = 0
        self._overwolf_roster = []
''', '''        self._overwolf_event_count = 0
        self._overwolf_supported_features = []
        self._overwolf_missing_features = []
        self._overwolf_roster = []
''')
patch("app.py", '''        self.statusBar().showMessage(
            f"Overwolf GEP: {name} · событий получено: {self._overwolf_event_count}", 5000
        )
        # Record only documented GEP payloads locally for later Replay Analyzer review.
''', '''        self.statusBar().showMessage(
            f"Overwolf GEP: {name} · событий получено: {self._overwolf_event_count}", 5000
        )
        if name == "GEP_FEATURES_READY":
            feature_data = event.get("data") if isinstance(event.get("data"), dict) else {}
            self._overwolf_supported_features = sorted({str(x) for x in feature_data.get("supportedFeatures", [])})
            self._overwolf_missing_features = sorted({str(x) for x in feature_data.get("missingFeatures", [])})
            if self._overwolf_missing_features:
                self.statusBar().showMessage(
                    "Overwolf GEP: не поддерживаются features — " + ", ".join(self._overwolf_missing_features), 15000
                )
            else:
                self.statusBar().showMessage(
                    f"Overwolf GEP: все {len(self._overwolf_supported_features)} запрошенных features поддерживаются.", 10000
                )
        elif name == "GEP_FEATURES_ERROR":
            self.statusBar().showMessage("Overwolf GEP: ошибка подписки на игровые события; проверь статус GEP в Overwolf.", 15000)
        # Record only documented GEP payloads locally for later Replay Analyzer review.
''')
patch("tests/test_overwolf_dota.py", "    def test_bad_payloads_return_empty(self):\n", "    def test_bad_payloads_return_empty(self):\n")

test = root / "tests/test_overwolf_feature_subscription.py"
test.write_text('''from pathlib import Path
import re


def test_requested_features_include_documented_dota2_features():
    source = (Path(__file__).parents[1] / "overwolf-prototype" / "main.js").read_text(encoding="utf-8")
    block = re.search(r"const requestedFeatures = \\[(.*?)\\];", source, re.S)
    assert block, "requestedFeatures declaration is missing"
    features = set(re.findall(r'"([a-z0-9_]+)"', block.group(1)))
    required = {
        "gep_internal", "game_state", "game_state_changed", "match_state_changed",
        "match_ended", "roster", "party", "me", "game", "hero_ability_changed",
        "hero_item_changed", "hero_ability_cooldown_changed", "hero_item_cooldown_changed",
    }
    assert required <= features


def test_unsupported_match_detected_feature_is_not_requested():
    source = (Path(__file__).parents[1] / "overwolf-prototype" / "main.js").read_text(encoding="utf-8")
    block = re.search(r"const requestedFeatures = \\[(.*?)\\];", source, re.S)
    features = set(re.findall(r'"([a-z0-9_]+)"', block.group(1)))
    assert "match_detected" not in features
''', encoding="utf-8")

(root / "CHANGELOG_STAGE33_GEP_FEATURE_AUDIT_RU.md").write_text("""# Stage 33 — аудит подписки Overwolf GEP

## Исправлено
- Повторно сверены запрашиваемые Dota 2 features с актуальной официальной таблицей Overwolf.
- Восстановлены документированные hero_ability_changed и hero_item_changed, ошибочно исключённые на Stage 32.
- Добавлена подписка на gep_internal для диагностики версии GEP.
- Приложение сохраняет списки поддерживаемых и отсутствующих features и показывает отсутствующие в строке состояния.
- Ошибка подписки теперь явно отображается пользователю.
- Добавлены статические регрессионные тесты; match_detected не запрашивается, поскольку официальная страница помечает его как недоступный.

## Ограничения
- Наличие feature в списке не гарантирует, что игра предоставит каждое поле в каждом режиме.
- Фактическое получение 10 игроков и героев проверяется в живой игре на Windows.
""", encoding="utf-8")

with (root / "CHANGELOG_STAGE32_GEP_LIFECYCLE_SYNC_RU.md").open("a", encoding="utf-8") as f:
    f.write("\n\n## Уточнение Stage 33\nОфициальная таблица Overwolf подтверждает, что hero_ability_changed и hero_item_changed являются поддерживаемыми features; они восстановлены в подписке Stage 33.\n")
with (root / "OVERWOLF_INTEGRATION_RU.md").open("a", encoding="utf-8") as f:
    f.write("\n\n## Stage 33 — аудит подписки features\nПоддерживаемые hero_ability_changed и hero_item_changed восстановлены; gep_internal запрашивается для диагностики. match_detected не запрашивается, так как официально отмечен как недоступный. Приложение сохраняет списки supported/missing и сообщает о недостающих features в строке состояния.\n")
print("Stage 33 GEP feature audit applied.")
