"""Apply Stage 135 exact local-catalog validation to Overwolf GEP heroes."""
from pathlib import Path

path = Path(__file__).resolve().parent / "intelligence_engine" / "overwolf_dota.py"
source = path.read_text(encoding="utf-8")

helper = '''def _catalog_hero(value: Any, hero_catalog: list[dict] | None) -> dict | None:
    """Resolve a provider hero value to one exact local catalog entry.

    GEP can provide either a numeric hero ID, an internal npc_dota_hero_* name,
    or a localized name. Unknown provider strings are never surfaced as heroes.
    """
    catalog = hero_catalog if isinstance(hero_catalog, list) else []
    if isinstance(value, bool) or value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    numeric_id = int(text) if text.isdigit() else None
    compact = text.rsplit(".", 1)[-1].casefold()
    for hero in catalog:
        if not isinstance(hero, dict):
            continue
        try:
            hero_id = int(hero.get("id"))
        except (TypeError, ValueError):
            hero_id = None
        internal = str(hero.get("name") or "").strip().casefold()
        localized = str(hero.get("localized_name") or "").strip()
        if numeric_id is not None and hero_id == numeric_id:
            return hero
        if localized and compact == localized.casefold():
            return hero
        if internal and compact == internal:
            return hero
        prefix = "npc_dota_hero_"
        if internal and compact.startswith(prefix) and internal.endswith(compact[len(prefix):]):
            return hero
    return None


'''
anchor = "def _live_match_status(game: dict | None) -> str:\n"
if helper not in source:
    if anchor not in source:
        raise SystemExit("Stage135: live-match status anchor missing")
    source = source.replace(anchor, helper + anchor, 1)

old = '''        hero = by_id.get(hero_id) if isinstance(hero_id, int) and hero_id > 0 else None
        side = ("ally" if team_id == local_team_id else "enemy") if local_team_id and team_id in (2, 3) else "unknown"
        raw_name = str(row.get("name") or "").strip()
        raw_hero = (hero.get("localized_name") or hero.get("name")) if hero else (row.get("hero") or None)
'''
new = '''        hero = by_id.get(hero_id) if isinstance(hero_id, int) and hero_id > 0 else None
        if hero is None:
            hero = _catalog_hero(row.get("hero"), heroes)
        side = ("ally" if team_id == local_team_id else "enemy") if local_team_id and team_id in (2, 3) else "unknown"
        raw_name = str(row.get("name") or "").strip()
        raw_hero = (hero.get("localized_name") or hero.get("name")) if hero else None
'''
if old in source:
    source = source.replace(old, new, 1)
elif "hero = _catalog_hero(row.get(\"hero\"), heroes)" not in source:
    raise SystemExit("Stage135: GEP roster hero-resolution anchor missing")

old = '''        "known_enemy_heroes": enemy_names,
        "draft_picks": draft_actions,
'''
new = '''        "known_enemy_heroes": enemy_names,
        "hero_resolution_policy": "exact_local_catalog_match_only",
        "draft_picks": draft_actions,
'''
if old in source:
    source = source.replace(old, new, 1)
elif '"hero_resolution_policy": "exact_local_catalog_match_only"' not in source:
    raise SystemExit("Stage135: live snapshot return anchor missing")

path.write_text(source, encoding="utf-8")

legacy_test = Path(__file__).resolve().parent / "tests" / "test_enemy_intelligence_stage35.py"
if legacy_test.exists():
    test_source = legacy_test.read_text(encoding="utf-8")
    old_test = '    assert evidence["confidence"] == "high"\\n    assert "roster.players.hero/heroName" in evidence["source"]\\n'
    new_test = '    assert evidence["confidence"] == "unknown"\\n    assert "roster.players.hero/heroName" in evidence["source"]\\n    assert snapshot["known_enemy_heroes"] == []\\n'
    if old_test in test_source:
        test_source = test_source.replace(old_test, new_test, 1)
        legacy_test.write_text(test_source, encoding="utf-8")
    elif 'assert evidence["confidence"] == "unknown"' not in test_source:
        raise SystemExit("Stage135: legacy GEP fallback test anchor missing")

print("Stage135 applied (or already present).")
