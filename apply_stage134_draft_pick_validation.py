"""Apply Stage 134 automatic draft-pick validation to the project root."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent
APP = ROOT / "app.py"
MODULE = ROOT / "intelligence_engine" / "draft_pick_validation.py"

MODULE_SOURCE = '''"""Validation for automatically detected enemy draft picks."""
from __future__ import annotations


def validate_enemy_pick_names(enemy_names, hero_catalog, own_name=None, *, limit=5):
    """Return canonical, unique enemy hero names and explicit rejection counts."""
    catalog = {}
    for hero in hero_catalog if isinstance(hero_catalog, list) else []:
        if not isinstance(hero, dict):
            continue
        name = hero.get("localized_name")
        if isinstance(name, str) and name.strip():
            canonical = " ".join(name.split())
            catalog[canonical.casefold()] = canonical
    own_key = " ".join(own_name.split()).casefold() if isinstance(own_name, str) else ""
    accepted, seen = [], set()
    rejected_unknown = rejected_duplicate = rejected_local = rejected_malformed = truncated = 0
    values = enemy_names if isinstance(enemy_names, (list, tuple, set)) else []
    for raw in values:
        if not isinstance(raw, str) or not raw.strip():
            rejected_malformed += 1
            continue
        key = " ".join(raw.split()).casefold()
        canonical = catalog.get(key)
        if canonical is None:
            rejected_unknown += 1
            continue
        if own_key and key == own_key:
            rejected_local += 1
            continue
        if key in seen:
            rejected_duplicate += 1
            continue
        seen.add(key)
        if len(accepted) >= max(0, int(limit)):
            truncated += 1
            continue
        accepted.append(canonical)
    return {"names": accepted, "rejected_unknown": rejected_unknown,
            "rejected_duplicate": rejected_duplicate, "rejected_local": rejected_local,
            "rejected_malformed": rejected_malformed, "truncated": truncated}
'''


def main():
    source = APP.read_text(encoding="utf-8")
    import_anchor = "from intelligence_engine.live_match_sync import build_gsi_live_snapshot, reconcile_live_match\\n"
    import_line = "from intelligence_engine.draft_pick_validation import validate_enemy_pick_names\\n"
    if import_line not in source:
        if import_anchor not in source:
            raise SystemExit("Stage134: app.py import anchor not found")
        source = source.replace(import_anchor, import_anchor + import_line, 1)
    old = '''        placeholder = "— Выберите героя —"
        enemy_names = list(dict.fromkeys(n for n in enemy_names if n and n != own_name))[:5]
        changed = False
'''
    new = '''        validation = validate_enemy_pick_names(enemy_names, self.heroes, own_name, limit=5)
        enemy_names = validation["names"]
        changed = False
'''
    if old in source:
        source = source.replace(old, new, 1)
    elif "validation = validate_enemy_pick_names(" not in source:
        raise SystemExit("Stage134: draft sync anchor not found")
    old_status = '''            if enemy_names:
                self.draft_gsi_status.setText(f"● {source}: получены подтверждённые герои противника — " + ", ".join(enemy_names) + ". Контрпики пересчитываются автоматически.")
            else:
                self.draft_gsi_status.setText(f"● {source}: подтверждённые пики противника пока не получены. Скрытые данные не восстанавливаются.")
'''
    new_status = '''            rejected = sum(validation[key] for key in (
                "rejected_unknown", "rejected_duplicate", "rejected_local",
                "rejected_malformed", "truncated",
            ))
            if enemy_names:
                suffix = f" Отфильтровано неподтверждённых/повторных записей: {rejected}." if rejected else ""
                self.draft_gsi_status.setText(
                    f"● {source}: проверенные пики противника — " + ", ".join(enemy_names)
                    + ". Контрпики пересчитываются автоматически." + suffix
                )
            else:
                detail = f" Отфильтровано записей: {rejected}." if rejected else ""
                self.draft_gsi_status.setText(
                    f"● {source}: подтверждённые пики противника пока не получены. "
                    "Скрытые данные не восстанавливаются." + detail
                )
'''
    if old_status in source:
        source = source.replace(old_status, new_status, 1)
    elif "rejected = sum(validation[key]" not in source:
        raise SystemExit("Stage134: draft status anchor not found")
    APP.write_text(source, encoding="utf-8")
    MODULE.parent.mkdir(parents=True, exist_ok=True)
    if not MODULE.exists():
        MODULE.write_text(MODULE_SOURCE, encoding="utf-8")
    print("Stage134 patch applied (or already present).")


if __name__ == "__main__":
    main()
