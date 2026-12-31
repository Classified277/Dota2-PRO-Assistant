from intelligence_engine.live_match_sync import reconcile_live_match

def gep(**overrides):
    data = {"observed_at":100.0,"match_id":"match-42","match_status":"live","local_team":"radiant",
            "players":[{"steam_id":"1","team_id":2,"hero":"Axe"},{"steam_id":"2","team_id":3,"hero":"Puck"},{"steam_id":"3","team_id":3,"hero":"Lion"}],
            "draft_picks":[],"bans":[]}
    data.update(overrides)
    return data

def gsi(**overrides):
    data = {"observed_at":100.0,"match_id":"match-42","match_status":"live","local_team":"radiant","local_hero":"Axe",
            "enemy_heroes":[{"hero":"  puck  ","source":"GSI"},{"hero":"Chen","source":"GSI"},{"hero":"chen","source":"GSI"},{"hero":None,"source":"GSI"},None]}
    data.update(overrides)
    return data

def test_merge_deduplicates_names_across_gep_and_gsi_case_and_spacing():
    result = reconcile_live_match(gsi(),gep(),now=101.0)
    assert result["known_enemy_heroes"] == ["Puck","Lion","Chen"]
    assert [row["hero"] for row in result["gsi_enemy_heroes"]] == ["Chen"]
    assert any("некорректных записей" in warning for warning in result["source_warnings"])

def test_merge_keeps_gep_first_seen_spelling_and_does_not_duplicate_gsi_alias():
    result = reconcile_live_match(gsi(enemy_heroes=[{"hero":"drow   ranger"},{"hero":"LION"}]),
        gep(players=[{"steam_id":"2","team_id":3,"hero":"Drow Ranger"},{"steam_id":"3","team_id":3,"hero":"Lion"}]),now=101.0)
    assert result["known_enemy_heroes"] == ["Drow Ranger","Lion"]
    assert result["gsi_enemy_heroes"] == []

def test_team_conflict_suppresses_enemy_merge_from_both_providers():
    result = reconcile_live_match(gsi(local_team="dire"),gep(),now=101.0)
    assert result["team_assignment_available"] is False
    assert result["known_enemy_heroes"] == []
    assert result["gsi_enemy_heroes"] == []

def test_match_id_conflict_clears_all_live_roster_and_picks():
    result = reconcile_live_match(gsi(match_id="other-match"),gep(),now=101.0)
    assert result["match_status"] == "unknown"
    assert result["players"] == []
    assert result["known_enemy_heroes"] == []
    assert result["gsi_merged"] is False

def test_stale_gsi_does_not_supplement_fresh_gep_enemy_roster():
    result = reconcile_live_match(gsi(observed_at=1.0,enemy_heroes=[{"hero":"Chen"}]),gep(),now=101.0)
    assert result["known_enemy_heroes"] == ["Puck","Lion"]
    assert result["gsi_enemy_heroes"] == []
    assert result["provider_freshness"]["gsi"] == "stale"

def test_duplicate_ban_names_are_normalized_without_inventing_entries():
    result = reconcile_live_match(gsi(),gep(bans=[{"team_id":2,"hero":"Chen"},{"team_id":3,"hero":" chen "},{"team_id":3,"hero":"Puck"}]),now=101.0)
    assert result["known_ban_heroes"] == ["Chen","Puck"]
