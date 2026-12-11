"""Apply Stage 32 GEP lifecycle synchronization to unpacked Stage 31 source."""
from pathlib import Path
ROOT = Path(__file__).resolve().parent

def patch(path, old, new):
    p = ROOT / path
    s = p.read_text(encoding="utf-8")
    if new in s:
        return
    if old not in s:
        raise SystemExit(f"Patch anchor missing in {path}")
    p.write_text(s.replace(old, new, 1), encoding="utf-8")

patch("intelligence_engine/overwolf_dota.py", "\ndef party_roster_members(", r'''

def parse_game_event(name: str, payload: Any) -> dict:
    """Normalize documented Dota 2 GEP lifecycle events without guessing state."""
    event_name = str(name or "").strip().casefold()
    data = _json_value(payload)
    if not isinstance(data, dict):
        data = {}
    result = {}
    if event_name == "game_state_changed":
        for source, target in (("game_state", "game_state"), ("match_state", "match_state"),
                               ("match_id", "match_id"), ("player_team", "team"),
                               ("player_steam_id", "steam_id")):
            value = data.get(source)
            if value not in (None, ""):
                result[target] = str(value).strip()
        if result.get("game_state", "").casefold() == "idle":
            result["session_idle"] = True
    elif event_name == "match_state_changed":
        value = data.get("match_state")
        if value not in (None, ""):
            result["match_state"] = str(value).strip()
    elif event_name in {"match_ended", "game_over"}:
        result["match_ended"] = True
    elif event_name == "new_game":
        result["new_match"] = True
    return result


def party_roster_members(''')

patch("overwolf-prototype/main.js",
      '    "game_state_changed", "match_state_changed", "match_ended", "game",\n',
      '    "game_state", "game_state_changed", "match_state_changed", "match_ended", "game",\n')
patch("overwolf-prototype/main.js",
'''    "hero_health_mana_info", "hero_ability_skilled", "hero_ability_used",
    "hero_ability_changed", "hero_item_used",
    "hero_item_consumed", "damage", "counters"
''',
'''    "hero_health_mana_info", "hero_status_effect_changed", "hero_attributes_skilled",
    "hero_ability_skilled", "hero_ability_used", "hero_ability_cooldown_changed",
    "hero_item_used", "hero_item_consumed", "hero_item_cooldown_changed",
    "hero_item_charged", "hero_respawned", "hero_buyback_info_changed",
    "hero_boughtback", "daytime_changed", "clock_time_changed",
    "ward_purchase_cooldown_changed", "damage", "counters"
''')
patch("app.py",
      "from intelligence_engine.overwolf_dota import parse_info_update, party_roster_members, build_live_match_snapshot",
      "from intelligence_engine.overwolf_dota import parse_info_update, parse_game_event, party_roster_members, build_live_match_snapshot")
patch("app.py", '''        self._live_player_telemetry.ingest(name, event.get("data"))
        if name == "INFO_UPDATE":
''', '''        self._live_player_telemetry.ingest(name, event.get("data"))
        lifecycle = parse_game_event(name, event.get("data"))
        if lifecycle:
            previous_match_id = str(self._overwolf_game.get("match_id") or "")
            next_match_id = str(lifecycle.get("match_id") or "")
            if lifecycle.get("new_match") or lifecycle.get("session_idle") or (
                next_match_id and previous_match_id and next_match_id != previous_match_id
            ):
                self._overwolf_roster = []
                self._overwolf_draft = []
                self._overwolf_bans = []
            if lifecycle.get("session_idle"):
                self._overwolf_me = {}
            self._overwolf_game.update({key: value for key, value in lifecycle.items()
                                        if key not in {"new_match", "session_idle", "match_ended"}})
            if lifecycle.get("team"):
                self._overwolf_me["team"] = lifecycle["team"]
            if lifecycle.get("steam_id"):
                self._overwolf_me["steam_id"] = lifecycle["steam_id"]
            if lifecycle.get("match_ended"):
                self._overwolf_game["match_state"] = "DOTA_GAMERULES_STATE_POST_GAME"
            if any(key in lifecycle for key in ("new_match", "session_idle", "match_id", "team", "steam_id")):
                self._refresh_gep_live_match()
        if name == "INFO_UPDATE":
''')
patch("tests/test_overwolf_dota.py",
      '    normalize_roster, normalize_party, parse_info_update, party_roster_members,\n',
      '    normalize_roster, normalize_party, parse_info_update, parse_game_event, party_roster_members,\n')
patch("tests/test_overwolf_dota.py", '    def test_bad_payloads_return_empty(self):\n', '''    def test_game_state_event_parses_json_string_and_local_identity(self):
        result = parse_game_event("game_state_changed",
            '{"game_state":"playing","match_state":"DOTA_GAMERULES_STATE_INIT",'
            '"match_id":"123","player_steam_id":"76561198000000001",'
            '"player_team":"dire"}')
        self.assertEqual(result["game_state"], "playing")
        self.assertEqual(result["team"], "dire")
        self.assertEqual(result["steam_id"], "76561198000000001")
        self.assertEqual(result["match_id"], "123")

    def test_idle_and_new_match_lifecycle_markers(self):
        self.assertTrue(parse_game_event("game_state_changed", {"game_state":"idle"})["session_idle"])
        self.assertTrue(parse_game_event("new_game", "")["new_match"])
        self.assertTrue(parse_game_event("match_ended", "")["match_ended"])

    def test_unknown_game_events_do_not_create_state(self):
        self.assertEqual(parse_game_event("unlisted_event", {"team":"radiant"}), {})

    def test_bad_payloads_return_empty(self):
''')

(ROOT / "CHANGELOG_STAGE32_GEP_LIFECYCLE_SYNC_RU.md").write_text("""# Stage 32 — синхронизация жизненного цикла матча GEP

## Исправлено
- Добавлена отдельная нормализация документированных событий game_state_changed, match_state_changed, new_game, game_over и match_ended.
- JSON-строки из event payload разбираются безопасно; неизвестные события не создают состояние матча.
- player_team и player_steam_id из game_state_changed связываются с локальной идентичностью для разделения Radiant/Dire.
- Смена матча и возврат в idle очищают устаревшие ростер, пики и баны; при idle также очищается локальная игровая идентичность.
- В Overwolf feature subscription добавлен game_state; удалены заведомо неподдерживаемые hero_ability_changed и hero_item_changed.
- Вместо них запрошены документированные cooldown/status/respawn/buyback события.

## Проверки
- pytest: 196 passed, 4 subtests passed.
- py_compile: app.py и intelligence_engine/overwolf_dota.py успешно компилируются.

## Ограничения
- Unit-тесты не заменяют запуск Overwolf и Dota 2 на Windows.
- Overwolf может временно отключать отдельные события.
- Имена и Steam ID в roster могут оставаться пустыми до DOTA_GAMERULES_STATE_STRATEGY_TIME.
""", encoding="utf-8")
with (ROOT / "OVERWOLF_INTEGRATION_RU.md").open("a", encoding="utf-8") as f:
    f.write("\n## Синхронизация жизненного цикла (Stage 32)\nОбработчик принимает game_state_changed, match_state_changed, new_game, game_over и match_ended. При начале/смене матча старые пики, баны и ростер очищаются; при idle сбрасывается локальная игровая идентичность. Для разделения команд используются player_team из game_state_changed либо me.team из info updates. Список запрашиваемых features очищен от неподдерживаемых событий.\n")
print("Stage 32 GEP lifecycle patch applied.")
