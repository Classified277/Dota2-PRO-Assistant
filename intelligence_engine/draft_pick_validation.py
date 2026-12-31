"""Validation for automatically detected enemy draft picks.

Only hero names present in the local Dota hero catalog are accepted. This
module does not infer hidden picks or fill missing roster slots.
"""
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
