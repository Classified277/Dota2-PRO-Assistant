from intelligence_engine.live_match_sync import reconcile_live_match


def test_stale_gep_roster_expires_and_is_reported():
    gep = {
        "observed_at": 800.0, "match_id": "match-1", "match_status": "live",
        "local_team": "radiant", "players": [{"hero": "Puck", "team_id": 3}],
        "known_enemy_heroes": ["Puck"], "team_assignment_available": True,
    }
    merged = reconcile_live_match({}, gep, now=1000.0)
    assert merged["provider_freshness"]["gep"] == "stale"
    assert merged["provider_freshness"]["gsi"] == "unavailable"
    assert merged["sources"] == []
    assert merged.get("players", []) == []
    assert merged.get("known_enemy_heroes", []) == []
    assert any("устарел" in warning for warning in merged["source_warnings"])


def test_missing_gep_timestamp_is_not_treated_as_fresh():
    merged = reconcile_live_match({}, {"players": [{"hero": "Puck"}]}, now=1000.0)
    assert merged["provider_freshness"]["gep"] == "stale"
    assert merged.get("players", []) == []
    assert merged["sources"] == []


def test_fresh_gsi_remains_available_when_gep_snapshot_expires():
    gsi = {
        "observed_at": 995.0, "match_id": "match-1", "match_status": "live",
        "local_team": "radiant",
        "enemy_heroes": [{"hero": "Puck", "source": "GSI", "confidence": "high"}],
    }
    gep = {
        "observed_at": 800.0, "match_id": "match-1", "match_status": "live",
        "local_team": "radiant", "players": [{"hero": "Shadow Fiend", "team_id": 3}],
        "known_enemy_heroes": ["Shadow Fiend"],
    }
    merged = reconcile_live_match(gsi, gep, now=1000.0)
    assert merged["provider_freshness"]["gsi"] == "fresh"
    assert merged["provider_freshness"]["gep"] == "stale"
    assert merged["sources"] == ["GSI"]
    assert merged["known_enemy_heroes"] == ["Puck"]
    assert "Shadow Fiend" not in merged["known_enemy_heroes"]


def test_stale_gsi_does_not_override_fresh_gep_roster():
    gsi = {
        "observed_at": 900.0, "match_id": "match-1", "match_status": "live",
        "local_team": "dire", "enemy_heroes": [{"hero": "Puck"}],
    }
    gep = {
        "observed_at": 995.0, "match_id": "match-1", "match_status": "live",
        "local_team": "radiant", "players": [{"hero": "Puck", "team_id": 3}],
        "known_enemy_heroes": ["Puck"], "team_assignment_available": True,
    }
    merged = reconcile_live_match(gsi, gep, now=1000.0)
    assert merged["provider_freshness"]["gsi"] == "stale"
    assert merged["provider_freshness"]["gep"] == "fresh"
    assert merged["sources"] == ["GEP"]
    assert merged["local_team"] == "radiant"
    assert merged["known_enemy_heroes"] == ["Puck"]
