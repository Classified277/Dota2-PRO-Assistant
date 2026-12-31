"""Apply Stage 136 GSI/GEP reconciliation hardening to a full source tree."""
from pathlib import Path

target = Path(__file__).resolve().parent / "intelligence_engine" / "live_match_sync.py"
source = target.read_text(encoding="utf-8")

helper_anchor = "def _gsi_is_fresh(snapshot: dict, now: float, max_age: float) -> bool:\\n"
helper = """def _hero_key(value: Any) -> str | None:
    text = _clean_text(value)
    if not text:
        return None
    return " ".join(text.split()).casefold()


def _dedupe_hero_names(values) -> list[str]:
    result = []
    seen = set()
    try:
        iterator = iter(values) if not isinstance(values, (str, bytes, dict)) else iter(())
    except TypeError:
        iterator = iter(())
    for value in iterator:
        text = _clean_text(value)
        key = _hero_key(text)
        if not text or not key or key in seen:
            continue
        seen.add(key)
        result.append(" ".join(text.split()))
    return result


"""
if "def _hero_key(" not in source:
    if helper_anchor not in source:
        raise SystemExit("Stage136: helper insertion anchor not found")
    source = source.replace(helper_anchor, helper + helper_anchor, 1)

old = """        enemy_names = [str(row.get("hero")) for row in enemies if row.get("hero")]
        enemy_names.extend(str(row.get("hero")) for row in draft if row.get("side") == "enemy" and row.get("hero"))
        result["known_enemy_heroes"] = list(dict.fromkeys(enemy_names))
        result["known_ban_heroes"] = list(dict.fromkeys(
            str(row.get("hero")) for row in bans if row.get("hero")
        ))
"""
new = """        enemy_names = [row.get("hero") for row in enemies if row.get("hero")]
        enemy_names.extend(row.get("hero") for row in draft if row.get("side") == "enemy" and row.get("hero"))
        result["known_enemy_heroes"] = _dedupe_hero_names(enemy_names)
        result["known_ban_heroes"] = _dedupe_hero_names(
            row.get("hero") for row in bans if row.get("hero")
        )
"""
if old in source:
    source = source.replace(old, new, 1)

old = """    existing = {str(x).casefold() for x in result.get("known_enemy_heroes", []) if x}
    supplemental = []
    for row in gsi_enemy_rows if isinstance(gsi_enemy_rows, list) else []:
        if not isinstance(row, dict):
            continue
        hero_name = _clean_text(row.get("hero"))
        if hero_name and hero_name.casefold() not in existing:
            supplemental.append(dict(row))
            existing.add(hero_name.casefold())
    result["gsi_enemy_heroes"] = supplemental
    if supplemental:
        result["known_enemy_heroes"] = list(result.get("known_enemy_heroes", [])) + [r["hero"] for r in supplemental]
"""
new = """    existing = {_hero_key(x) for x in result.get("known_enemy_heroes", []) if _hero_key(x)}
    supplemental = []
    rejected_gsi_rows = 0
    for row in gsi_enemy_rows if isinstance(gsi_enemy_rows, list) else []:
        if not isinstance(row, dict):
            rejected_gsi_rows += 1
            continue
        hero_name = _clean_text(row.get("hero"))
        hero_key = _hero_key(hero_name)
        if not hero_name or not hero_key:
            rejected_gsi_rows += 1
            continue
        if hero_key in existing:
            continue
        normalized_row = dict(row)
        normalized_row["hero"] = " ".join(hero_name.split())
        normalized_row["source"] = _clean_text(row.get("source")) or "Dota 2 GSI"
        supplemental.append(normalized_row)
        existing.add(hero_key)
    result["gsi_enemy_heroes"] = supplemental
    result["known_enemy_heroes"] = _dedupe_hero_names(
        list(result.get("known_enemy_heroes", [])) + [r["hero"] for r in supplemental]
    )
    if rejected_gsi_rows:
        warnings.append(f"GSI: отброшено некорректных записей героев — {rejected_gsi_rows}.")
"""
if old in source:
    source = source.replace(old, new, 1)

target.write_text(source, encoding="utf-8")
print("Stage 136 applied.")
