from pathlib import Path

module = Path("intelligence_engine/integration_diagnostics.py")
source = module.read_text(encoding="utf-8")
if "gsi_config_installed: bool = False" not in source:
    source = source.replace(
        "    gsi_last_payload_at: Any = 0,\n    gep_last_event_at: Any = 0,\n",
        "    gsi_last_payload_at: Any = 0,\n    gsi_config_installed: bool = False,\n    gep_last_event_at: Any = 0,\n",
        1,
    )
    source = source.replace(
        '    if gsi_freshness == "waiting":\n        warnings.append("No GSI payload has been observed in this app session.")\n',
        '    if gsi_freshness == "waiting":\n'
        '        warnings.append("No GSI payload has been observed in this app session.")\n'
        '        if gsi_listener_running and gsi_config_installed:\n'
        '            warnings.append(\n'
        '                "GSI config is present but no payload arrived; check the Dota 2 launch option "\n'
        '                "-gamestateintegration and fully restart the game."\n'
        '            )\n',
        1,
    )
    source = source.replace(
        '        "gsi": {\n'
        '            "listener": "listening" if gsi_listener_running else "unavailable",\n'
        '            "last_payload": gsi_freshness,\n'
        '            "last_payload_age_seconds": gsi_age,\n'
        '            "freshness_threshold_seconds": 75,\n'
        '        },\n',
        '        "gsi": {\n'
        '            "listener": "listening" if gsi_listener_running else "unavailable",\n'
        '            "config": "installed" if gsi_config_installed else "not_confirmed",\n'
        '            "last_payload": gsi_freshness,\n'
        '            "last_payload_age_seconds": gsi_age,\n'
        '            "launch_option_guidance": (\n'
        '                "check_-gamestateintegration"\n'
        '                if gsi_listener_running and gsi_config_installed and gsi_freshness == "waiting"\n'
        '                else "not_needed_for_current_observation"\n'
        '                if gsi_freshness == "recent"\n'
        '                else "not_diagnosed"\n'
        '            ),\n'
        '            "freshness_threshold_seconds": 75,\n'
        '        },\n',
        1,
    )
    source = source.replace(
        '        f"GSI: listener={gsi.get(\'listener\')} · данные={gsi.get(\'last_payload\')} · {age(gsi.get(\'last_payload_age_seconds\'))}",\n',
        '        f"GSI: listener={gsi.get(\'listener\')} · конфиг={gsi.get(\'config\', \'unknown\')} · данные={gsi.get(\'last_payload\')} · {age(gsi.get(\'last_payload_age_seconds\'))}",\n',
        1,
    )
    source = source.replace(
        '    for warning in report.get("warnings", [])[:10]:\n',
        '    if gsi.get("launch_option_guidance") == "check_-gamestateintegration":\n'
        '        lines.append("Проверка запуска: добавьте -gamestateintegration в Steam → Dota 2 → Свойства → Параметры запуска, затем перезапустите игру.")\n'
        '    for warning in report.get("warnings", [])[:10]:\n',
        1,
    )
    module.write_text(source, encoding="utf-8")

app = Path("app.py")
source = app.read_text(encoding="utf-8")
old = (
    '            gsi_last_payload_at=getattr(self, "_gsi_last_payload_at", 0.0),\n'
    '            gep_last_event_at=getattr(self, "_gep_last_update_at", 0.0),\n'
)
new = (
    '            gsi_last_payload_at=getattr(self, "_gsi_last_payload_at", 0.0),\n'
    '            gsi_config_installed=bool(\n'
    '                getattr(self, "gsi_config_path", None)\n'
    '                and Path(self.gsi_config_path).is_file()\n'
    '            ),\n'
    '            gep_last_event_at=getattr(self, "_gep_last_update_at", 0.0),\n'
)
if old in source:
    source = source.replace(old, new, 1)
    app.write_text(source, encoding="utf-8")
elif "gsi_config_installed=bool(" not in source:
    raise SystemExit("Stage 133 app.py anchor not found")
print("Stage 133 GSI diagnostics patch applied")
