from intelligence_engine.live_player_telemetry import LivePlayerTelemetry


class Clock:
    def __init__(self, value=1000.0):
        self.value = value

    def __call__(self):
        return self.value

    def advance(self, seconds):
        self.value += seconds


def test_telemetry_becomes_stale_when_provider_stops_updating():
    clock = Clock()
    telemetry = LivePlayerTelemetry(clock=clock, stale_after_seconds=20)
    telemetry.ingest("new_game", {"match_id": "match-a"})
    telemetry.ingest("kill", {"kills": 2})
    assert telemetry.snapshot()["stale"] is False
    clock.advance(21)
    snapshot = telemetry.snapshot()
    assert snapshot["stale"] is True
    assert snapshot["age_seconds"] == 21.0


def test_new_valid_event_restores_freshness():
    clock = Clock()
    telemetry = LivePlayerTelemetry(clock=clock, stale_after_seconds=20)
    telemetry.ingest("new_game", {"match_id": "match-a"})
    telemetry.ingest("kill", {"kills": 2})
    clock.advance(30)
    assert telemetry.snapshot()["stale"] is True
    telemetry.ingest("gold", {"gold": 900})
    assert telemetry.snapshot()["stale"] is False


def test_events_from_a_different_match_are_ignored():
    telemetry = LivePlayerTelemetry()
    telemetry.ingest("new_game", {"match_id": "match-a"})
    telemetry.ingest("kill", {"match_id": "match-a", "kills": 3})
    telemetry.ingest("kill", {"match_id": "match-old", "kills": 99})
    assert telemetry.snapshot()["values"]["kills"] == 3
    assert telemetry.snapshot()["match_id"] == "match-a"


def test_delayed_lower_total_counters_do_not_roll_back_session():
    telemetry = LivePlayerTelemetry()
    telemetry.ingest("new_game", {"match_id": "match-a"})
    telemetry.ingest("kill", {"kills": 4})
    telemetry.ingest("kill", {"kills": 2})
    telemetry.ingest("cs", {"last_hits": 50, "denies": 8})
    telemetry.ingest("cs", {"last_hits": 40, "denies": 7})
    values = telemetry.snapshot()["values"]
    assert values["kills"] == 4
    assert values["last_hits"] == 50
    assert values["denies"] == 8


def test_idle_reset_clears_freshness_and_counters():
    clock = Clock()
    telemetry = LivePlayerTelemetry(clock=clock)
    telemetry.ingest("new_game", {"match_id": "match-a"})
    telemetry.ingest("kill", {"kills": 4})
    telemetry.ingest("game_state_changed", {"game_state": "idle"})
    snapshot = telemetry.snapshot()
    assert snapshot["last_update_at"] is None
    assert snapshot["stale"] is False
    assert snapshot["values"]["kills"] is None
