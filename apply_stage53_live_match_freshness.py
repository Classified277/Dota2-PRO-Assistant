"""Stage 53: expire stale GEP snapshots before reconciling live match data."""
from pathlib import Path

module = Path("intelligence_engine/live_match_sync.py")
source = module.read_text(encoding="utf-8")
old = '''def reconcile_live_match(gsi_snapshot: dict | None, gep_snapshot: dict | None, *, now=None,
                         max_gsi_age: float = GSI_MAX_AGE_SECONDS) -> dict:
    """Merge fresh GSI with persistent GEP facts without guessing or mixing matches."""
    now_value = float(now if now is not None else time.time())
    gsi = gsi_snapshot if isinstance(gsi_snapshot, dict) else {}
    gep = dict(gep_snapshot) if isinstance(gep_snapshot, dict) else {}
    gsi_fresh = _gsi_is_fresh(gsi, now_value, max_gsi_age)
'''
new = '''def reconcile_live_match(gsi_snapshot: dict | None, gep_snapshot: dict | None, *, now=None,
                         max_gsi_age: float = GSI_MAX_AGE_SECONDS,
                         max_gep_age: float = 90.0) -> dict:
    """Merge fresh GSI/GEP facts; stale provider rosters are never carried forward."""
    now_value = float(now if now is not None else time.time())
    gsi = gsi_snapshot if isinstance(gsi_snapshot, dict) else {}
    gep = dict(gep_snapshot) if isinstance(gep_snapshot, dict) else {}
    try:
        gep_stamp = float(gep.get("observed_at"))
        gep_age = now_value - gep_stamp
        gep_fresh = math.isfinite(gep_stamp) and -1.0 <= gep_age <= max(1.0, float(max_gep_age))
    except (TypeError, ValueError, OverflowError):
        gep_age = None
        gep_fresh = False
    if not gep_fresh:
        gep = {}
    gsi_fresh = _gsi_is_fresh(gsi, now_value, max_gsi_age)
'''
if old not in source:
    raise SystemExit("Stage 53: expected reconcile function not found; refusing patch.")
source = source.replace(old, new, 1)
old2 = '''    result["gsi_merged"] = bool(gsi_fresh and not team_conflict)
    result["source_warnings"] = warnings
'''
new2 = '''    result["gsi_merged"] = bool(gsi_fresh and not team_conflict)
    result["provider_freshness"] = {
        "gsi": "fresh" if gsi_fresh else ("stale" if gsi else "unavailable"),
        "gep": "fresh" if gep_fresh else ("stale" if gep_snapshot else "unavailable"),
        "gsi_age_seconds": round(max(0.0, now_value - float(gsi.get("observed_at"))), 1) if gsi_fresh else None,
        "gep_age_seconds": round(max(0.0, float(gep_age)), 1) if gep_fresh else None,
    }
    if gep_snapshot and not gep_fresh:
        warnings.append("Снимок Overwolf GEP устарел; состав и пики скрыты до получения новых событий.")
    result["source_warnings"] = warnings
'''
if old2 not in source:
    raise SystemExit("Stage 53: expected result block not found; refusing patch.")
source = source.replace(old2, new2, 1)
module.write_text(source, encoding="utf-8")

tests = Path("tests/test_live_match_sync_stage36.py")
test_source = tests.read_text(encoding="utf-8")
marker = "def test_stale_gep_roster_is_not_reused_when_gsi_reconnects():"
if marker not in test_source:
    test_source += '''

def test_stale_gep_roster_is_not_reused_when_gsi_reconnects():
    gsi = build_gsi_live_snapshot({
        "player": {"team": "radiant"},
        "map": {"matchid": "900", "game_state": "DOTA_GAMERULES_STATE_GAME_IN_PROGRESS"},
    }, observed_at=200)
    stale_gep = gep_snapshot(observed_at=100)
    merged = reconcile_live_match(gsi, stale_gep, now=201, max_gep_age=90)
    assert merged["players"] == []
    assert merged["allies"] == []
    assert merged["enemies"] == []
    assert merged["provider_freshness"]["gep"] == "stale"
    assert any("GEP" in warning and "устарел" in warning for warning in merged["source_warnings"])


def test_fresh_gep_roster_survives_temporary_gsi_disconnect():
    snapshot = build_gsi_live_snapshot({"player": {"team": "dire"}, "map": {"matchid": "900"}}, observed_at=100)
    merged = reconcile_live_match(snapshot, gep_snapshot(), now=101)
    assert merged["provider_freshness"]["gep"] == "fresh"
    assert merged["provider_freshness"]["gsi"] == "fresh"
    assert len(merged["players"]) == 2


def test_missing_gep_timestamp_is_not_treated_as_fresh():
    gsi = build_gsi_live_snapshot({"player": {"team": "radiant"}, "map": {"matchid": "900"}}, observed_at=100)
    merged = reconcile_live_match(gsi, gep_snapshot(observed_at=None), now=101)
    assert merged["players"] == []
    assert merged["provider_freshness"]["gep"] == "stale"
'''
tests.write_text(test_source, encoding="utf-8")
print("Stage 53 live-match provider freshness patch applied.")
