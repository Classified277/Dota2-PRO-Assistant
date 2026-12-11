"""Stage 55: live player telemetry freshness, match isolation and counter integrity."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent
module = ROOT / "intelligence_engine" / "live_player_telemetry.py"
s = module.read_text(encoding="utf-8")
s = s.replace('import json\nfrom typing import Any\n', 'import json\nimport time\nfrom typing import Any, Callable\n')
s = s.replace('''class LivePlayerTelemetry:
    """Normalize documented local-player GEP counters without persisting them."""

    def __init__(self):
        self.reset()
''', '''class LivePlayerTelemetry:
    """Normalize documented local-player GEP counters without persisting them."""

    MONOTONIC_COUNTERS = {
        "kills", "assists", "deaths", "last_hits", "denies", "level",
        "damage_hero", "damage_tower",
    }

    def __init__(self, *, clock: Callable[[], float] = time.time, stale_after_seconds: float = 30.0):
        self.clock = clock
        self.stale_after_seconds = max(5.0, float(stale_after_seconds))
        self.reset()
''')
s = s.replace('''        self.values = {key: None for key in _LIMITS}
        self.received = set()

    def _set(self, key: str, value: Any):
        parsed = _number(value, _LIMITS[key])
        if parsed is not None:
            self.values[key] = parsed
            self.received.add(key)
''', '''        self.values = {key: None for key in _LIMITS}
        self.received = set()
        self.last_update_at = None

    def _touch(self):
        try:
            stamp = float(self.clock())
        except (TypeError, ValueError, OverflowError):
            return
        if stamp == stamp and abs(stamp) != float("inf"):
            self.last_update_at = stamp

    def _set(self, key: str, value: Any):
        parsed = _number(value, _LIMITS[key])
        if parsed is not None:
            previous = self.values.get(key)
            if key in self.MONOTONIC_COUNTERS and previous is not None and parsed < previous:
                return
            self.values[key] = parsed
            self.received.add(key)
            self._touch()
''')
s = s.replace('''        if name in {"new_game", "game_state_changed"}:
            state = str(data.get("game_state") or "").casefold()
            match_id = data.get("match_id")
            if name == "new_game" or state == "playing":
                if match_id and self.match_id and str(match_id) != self.match_id:
                    self.reset(str(match_id))
                elif match_id:
                    self.match_id = str(match_id)
                self.active = True
                self.ended = False
            elif state in {"idle", "spectating"}:
                self.reset()
            return self.snapshot()
''', '''        if name in {"new_game", "game_state_changed"}:
            state = str(data.get("game_state") or "").casefold()
            match_id = data.get("match_id")
            if name == "new_game" or state == "playing":
                if match_id and self.match_id and str(match_id) != self.match_id:
                    self.reset(str(match_id))
                elif match_id:
                    self.match_id = str(match_id)
                self.active = True
                self.ended = False
                self._touch()
            elif state in {"idle", "spectating"}:
                self.reset()
            return self.snapshot()

        event_match_id = data.get("match_id")
        if event_match_id and self.match_id and str(event_match_id) != self.match_id:
            return self.snapshot()
''')
s = s.replace('''        if name == "game_over":
            self.ended = True
            self.active = False
            return self.snapshot()
        if name == "match_ended":
            self.ended = True
            self.active = False
            return self.snapshot()
''', '''        if name == "game_over":
            self.ended = True
            self.active = False
            self._touch()
            return self.snapshot()
        if name == "match_ended":
            self.ended = True
            self.active = False
            self._touch()
            return self.snapshot()
''')
s = s.replace('''        return {
            "active": self.active,
            "ended": self.ended,
            "match_id": self.match_id,
            "values": dict(self.values),
            "received": sorted(self.received),
            "source": "Overwolf GEP · local player",
            "scope": "current_match_only",
        }
''', '''        try:
            age = max(0.0, float(self.clock()) - self.last_update_at) if self.last_update_at is not None else None
        except (TypeError, ValueError, OverflowError):
            age = None
        stale = bool(self.active and self.received and age is not None and age > self.stale_after_seconds)
        return {
            "active": self.active,
            "ended": self.ended,
            "stale": stale,
            "age_seconds": round(age, 1) if age is not None else None,
            "last_update_at": self.last_update_at,
            "match_id": self.match_id,
            "values": dict(self.values),
            "received": sorted(self.received),
            "source": "Overwolf GEP · local player",
            "scope": "current_match_only",
        }
''')
module.write_text(s, encoding="utf-8")

app = ROOT / "app.py"
a = app.read_text(encoding="utf-8")
anchor = '        self._game_watch_timer.timeout.connect(self._refresh_live_provider_freshness)\n'
if 'self._game_watch_timer.timeout.connect(self._refresh_live_player_telemetry)' not in a:
    if anchor not in a:
        raise SystemExit("Stage 55 timer anchor missing")
    a = a.replace(anchor, anchor + '        self._game_watch_timer.timeout.connect(self._refresh_live_player_telemetry)\n', 1)
old = '        state = "Матч завершён · итоговые данные сессии" if snapshot["ended"] else "Матч активен · данные обновляются в реальном времени"\n'
new = '''        if snapshot.get("ended"):
            state = "Матч завершён · итоговые данные сессии"
        elif snapshot.get("stale"):
            state = f"Нет свежих обновлений GEP · последние данные {int(snapshot.get('age_seconds') or 0)} сек. назад"
        else:
            state = "Матч активен · данные обновляются в реальном времени"
'''
if new not in a:
    if old not in a:
        raise SystemExit("Stage 55 telemetry status anchor missing")
    a = a.replace(old, new, 1)
app.write_text(a, encoding="utf-8")
print("Stage 55 live telemetry reliability applied.")
