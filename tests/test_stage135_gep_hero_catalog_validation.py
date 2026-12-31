from intelligence_engine.overwolf_dota import build_live_match_snapshot


HEROES = [
    {"id": 1, "name": "npc_dota_hero_antimage", "localized_name": "Anti-Mage"},
    {"id": 2, "name": "npc_dota_hero_axe", "localized_name": "Axe"},
    {"id": 3, "name": "npc_dota_hero_puck", "localized_name": "Puck"},
]


def test_roster_hero_internal_name_is_resolved_to_catalog_localized_name():
    snapshot = build_live_match_snapshot(
        [{"steam_id": "76561197960265729", "name": "Enemy", "team_id": 3,
          "hero_id": 0, "hero": "npc_dota_hero_axe"}],
        {"team": "radiant"}, HEROES,
    )
    assert snapshot["known_enemy_heroes"] == ["Axe"]
    assert snapshot["enemies"][0]["hero"] == "Axe"
    assert snapshot["hero_resolution_policy"] == "exact_local_catalog_match_only"


def test_unknown_roster_hero_string_is_not_exposed_as_confirmed_enemy_pick():
    snapshot = build_live_match_snapshot(
        [{"steam_id": "76561197960265729", "name": "Enemy", "team_id": 3,
          "hero_id": 0, "hero": "npc_dota_hero_not_in_catalog"}],
        {"team": "radiant"}, HEROES,
    )
    assert snapshot["known_enemy_heroes"] == []
    assert snapshot["enemies"][0]["hero"] is None
    assert snapshot["enemies"][0]["evidence"]["hero"]["confidence"] == "unknown"


def test_valid_numeric_hero_id_takes_precedence_over_untrusted_text_name():
    snapshot = build_live_match_snapshot(
        [{"steam_id": "76561197960265729", "name": "Enemy", "team_id": 3,
          "hero_id": 2, "hero": "wrong/untrusted/value"}],
        {"team": "radiant"}, HEROES,
    )
    assert snapshot["known_enemy_heroes"] == ["Axe"]


def test_unknown_side_does_not_promote_catalogued_hero_to_enemy_pick():
    snapshot = build_live_match_snapshot(
        [{"steam_id": "76561197960265729", "name": "Unknown side", "team_id": 0,
          "hero_id": 2}],
        {}, HEROES,
    )
    assert snapshot["known_enemy_heroes"] == []
    assert snapshot["players"][0]["side"] == "unknown"
