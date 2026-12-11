"""Stage 54: expose provider freshness and expire cached live-match UI data."""
from pathlib import Path

module = Path("intelligence_engine/live_match_sync.py")
module_source = module.read_text(encoding="utf-8")
provider_report = """"provider_freshness": {
                "gsi": "fresh" if gsi_fresh else ("stale" if gsi else "unavailable"),
                "gep": "fresh" if gep_fresh else ("stale" if gep_snapshot else "unavailable"),
                "gsi_age_seconds": round(max(0.0, now_value - float(gsi.get("observed_at"))), 1) if gsi_fresh else None,
                "gep_age_seconds": round(max(0.0, float(gep_age)), 1) if gep_fresh else None,
            },
            """
needle_mismatch = """            "gsi_merged": False,
            "source_warnings": ["GSI match_id не совпадает с GEP; данные обоих снимков скрыты до синхронизации матча."],
"""
replacement_mismatch = """            "gsi_merged": False,
            """ + provider_report + """"source_warnings": ["GSI match_id не совпадает с GEP; данные обоих снимков скрыты до синхронизации матча."],
"""
if needle_mismatch in module_source:
    module_source = module_source.replace(needle_mismatch, replacement_mismatch, 1)
needle_ended = """            "gsi_merged": False, "source_warnings": [],
"""
replacement_ended = """            "gsi_merged": False,
            """ + provider_report + """"source_warnings": [],
"""
if needle_ended in module_source:
    module_source = module_source.replace(needle_ended, replacement_ended, 1)
if module_source.count('"gsi": "fresh"') < 2:
    raise SystemExit("Stage 54: failed to add provider status to all reconciliation outcomes.")
module.write_text(module_source, encoding="utf-8")

app = Path("app.py")
s = app.read_text(encoding="utf-8")
replacements = [
    ('        self._gep_last_update_at = 0.0\n        self._gsi_live_snapshot = {}',
     '        self._gep_last_update_at = 0.0\n        self._gep_last_snapshot_at = 0.0\n        self._gsi_live_snapshot = {}',
     "initialize GEP snapshot clock"),
    ('        self._game_watch_timer.timeout.connect(self._refresh_integration_diagnostics)\n        self._game_watch_timer.start()',
     '        self._game_watch_timer.timeout.connect(self._refresh_integration_diagnostics)\n        self._game_watch_timer.timeout.connect(self._refresh_live_provider_freshness)\n        self._game_watch_timer.start()',
     "schedule freshness expiry checks"),
    ('            if clear_live_data or any(key in lifecycle for key in ("match_id", "team", "steam_id")):\n                self._refresh_gep_live_match(clear_stale_draft=clear_live_data)',
     '            if clear_live_data or any(key in lifecycle for key in ("match_id", "team", "steam_id")):\n                self._gep_last_snapshot_at = time.time()\n                self._refresh_gep_live_match(clear_stale_draft=clear_live_data)',
     "timestamp lifecycle snapshot updates"),
    ('            if any(key in normalized for key in ("roster", "draft", "bans", "me", "game")):\n                self._refresh_gep_live_match(clear_stale_draft=roster_cleared or game_cleared)',
     '            if any(key in normalized for key in ("roster", "draft", "bans", "me", "game")):\n                self._gep_last_snapshot_at = time.time()\n                self._refresh_gep_live_match(clear_stale_draft=roster_cleared or game_cleared)',
     "timestamp GEP snapshot updates only"),
    ('        self._gep_live_match["observed_at"] = float(getattr(self, "_gep_last_update_at", 0.0) or 0.0)',
     '        self._gep_live_match["observed_at"] = float(getattr(self, "_gep_last_snapshot_at", 0.0) or 0.0)',
     "use snapshot-specific GEP timestamp"),
]
for old, new, label in replacements:
    if old not in s:
        raise SystemExit(f"Stage 54: expected app anchor missing ({label}); refusing partial patch.")
    s = s.replace(old, new, 1)

method_anchor = '    def _refresh_gep_live_match(self, *, clear_stale_draft=False):\n'
method = '''    def _refresh_live_provider_freshness(self):
        """Re-evaluate provider ages on a timer so disconnected data expires visibly."""
        gep_snapshot = getattr(self, "_gep_live_match", {})
        gsi_snapshot = getattr(self, "_gsi_live_snapshot", {})
        self._merged_live_match = reconcile_live_match(gsi_snapshot, gep_snapshot, now=time.time())
        snapshot = self._merged_live_match
        freshness = snapshot.get("provider_freshness", {})
        def provider_text(name):
            state = freshness.get(name, "unavailable")
            age = freshness.get(name + "_age_seconds")
            if state == "fresh":
                return f"актуален · {int(age or 0)} с"
            if state == "stale":
                return "устарел · данные скрыты"
            return "нет данных"
        status_label = getattr(self, "live_match_freshness_label", None)
        if status_label is not None:
            status_label.setText("GSI: " + provider_text("gsi") + "   |   Overwolf GEP: " + provider_text("gep"))
        live_enemy_view = getattr(self, "enemy_live_result", None)
        if live_enemy_view is not None:
            if self.license_manager.allows("advanced_enemy_intelligence"):
                live_enemy_view.setPlainText(format_live_enemy_intelligence(snapshot))
            else:
                live_enemy_view.setPlainText("LIVE ENEMY INTELLIGENCE доступен в PRO. Базовые функции Dota 2 остаются доступны в FREE.")
        # Clear only automatically populated enemy slots when neither provider can
        # validate the cached roster. Manual hero selections are preserved.
        if freshness.get("gsi") != "fresh" and freshness.get("gep") != "fresh":
            had_cached_enemies = bool(getattr(self, "_last_gsi_enemies", []))
            if had_cached_enemies:
                self._last_gsi_enemies = []
                self._sync_draft_from_gsi([], None, source="Live Match · stale providers")
                if hasattr(self, "build_enemies"):
                    self.build_enemies.clear()
            if hasattr(self, "overlay"):
                self.overlay.set_match(getattr(self, "_last_gsi_hero", None), [])

'''
if method_anchor not in s:
    raise SystemExit("Stage 54: live-match refresh method anchor missing.")
if "def _refresh_live_provider_freshness(self):" not in s:
    s = s.replace(method_anchor, method + method_anchor, 1)

ui_old = '''        self.enemy_live_result = QTextEdit(); self.enemy_live_result.setReadOnly(True); self.enemy_live_result.setMinimumHeight(190)
        live_layout.addWidget(self.enemy_live_result); l.addWidget(live)
        if self.license_manager.allows("advanced_enemy_intelligence"):
            self.enemy_live_result.setPlainText(format_live_enemy_intelligence(getattr(self, "_gep_live_match", {})))
        else:
            self.enemy_live_result.setPlainText("LIVE ENEMY INTELLIGENCE доступен в PRO. Базовые функции Dota 2 остаются доступны в FREE.")
'''
ui_new = '''        self.live_match_freshness_label = QLabel("GSI: нет данных   |   Overwolf GEP: нет данных")
        self.live_match_freshness_label.setObjectName("Muted"); self.live_match_freshness_label.setWordWrap(True)
        live_layout.addWidget(self.live_match_freshness_label)
        self.enemy_live_result = QTextEdit(); self.enemy_live_result.setReadOnly(True); self.enemy_live_result.setMinimumHeight(190)
        live_layout.addWidget(self.enemy_live_result); l.addWidget(live)
        if self.license_manager.allows("advanced_enemy_intelligence"):
            self.enemy_live_result.setPlainText(format_live_enemy_intelligence(getattr(self, "_merged_live_match", {})))
        else:
            self.enemy_live_result.setPlainText("LIVE ENEMY INTELLIGENCE доступен в PRO. Базовые функции Dota 2 остаются доступны в FREE.")
        self._refresh_live_provider_freshness()
'''
if ui_old not in s:
    raise SystemExit("Stage 54: LIVE MATCH UI anchor missing.")
s = s.replace(ui_old, ui_new, 1)
app.write_text(s, encoding="utf-8")
print("Stage 54 live-match freshness UI and timer integration applied.")
