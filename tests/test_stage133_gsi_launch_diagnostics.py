from intelligence_engine.integration_diagnostics import (
    build_integration_diagnostics,
    format_integration_diagnostics,
)


def test_installed_config_and_running_listener_without_payload_shows_launch_option_guidance():
    report = build_integration_diagnostics(
        gsi_listener_running=True,
        gsi_config_installed=True,
        gep_bridge_running=True,
        now=1000,
    )
    assert report["gsi"]["config"] == "installed"
    assert report["gsi"]["last_payload"] == "waiting"
    assert report["gsi"]["launch_option_guidance"] == "check_-gamestateintegration"
    rendered = format_integration_diagnostics(report)
    assert "-gamestateintegration" in rendered
    assert "Параметры запуска" in rendered


def test_recent_gsi_payload_does_not_show_launch_option_warning():
    report = build_integration_diagnostics(
        gsi_listener_running=True,
        gsi_config_installed=True,
        gsi_last_payload_at=990,
        gep_bridge_running=True,
        now=1000,
    )
    assert report["gsi"]["last_payload"] == "recent"
    assert report["gsi"]["launch_option_guidance"] == "not_needed_for_current_observation"
    assert not any("-gamestateintegration" in warning for warning in report["warnings"])


def test_missing_config_is_not_reported_as_installed():
    report = build_integration_diagnostics(
        gsi_listener_running=True,
        gsi_config_installed=False,
        gep_bridge_running=True,
        now=1000,
    )
    assert report["gsi"]["config"] == "not_confirmed"
    assert report["gsi"]["launch_option_guidance"] == "not_diagnosed"
