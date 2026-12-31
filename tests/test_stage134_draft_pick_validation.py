from intelligence_engine.draft_pick_validation import validate_enemy_pick_names

HEROES = [
    {"id": 1, "localized_name": "Axe"},
    {"id": 2, "localized_name": "Puck"},
    {"id": 3, "localized_name": "Lion"},
    {"id": 4, "localized_name": "Chen"},
    {"id": 5, "localized_name": "Invoker"},
    {"id": 6, "localized_name": "Drow Ranger"},
]


def test_accepts_only_catalogued_unique_enemy_heroes_and_normalizes_spacing_case():
    result = validate_enemy_pick_names(
        [" puck ", "Puck", "unknown hero", "Lion", "Axe"], HEROES, own_name="Axe"
    )
    assert result["names"] == ["Puck", "Lion"]
    assert result["rejected_duplicate"] == 1
    assert result["rejected_unknown"] == 1
    assert result["rejected_local"] == 1


def test_rejects_malformed_values_and_does_not_invent_missing_picks():
    result = validate_enemy_pick_names([None, {}, "", "Chen"], HEROES)
    assert result["names"] == ["Chen"]
    assert result["rejected_malformed"] == 3
    assert len(result["names"]) == 1


def test_limits_to_five_unique_known_heroes_and_reports_truncation():
    result = validate_enemy_pick_names(
        ["Axe", "Puck", "Lion", "Chen", "Invoker", "Drow Ranger"], HEROES
    )
    assert result["names"] == ["Axe", "Puck", "Lion", "Chen", "Invoker"]
    assert result["truncated"] == 1


def test_empty_or_invalid_catalog_cannot_authorize_unknown_pick_names():
    result = validate_enemy_pick_names(["Axe", "Puck"], None)
    assert result["names"] == []
    assert result["rejected_unknown"] == 2
