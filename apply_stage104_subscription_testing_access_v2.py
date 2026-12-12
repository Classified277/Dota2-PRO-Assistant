from pathlib import Path
import argparse
import subprocess
import sys

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True)
    root = Path(parser.parse_args().project)
    original = Path(__file__).with_name("apply_stage104_subscription_testing_access.py")
    subprocess.run([sys.executable, str(original), "--project", str(root)], check=True)
    channel = root / "build_channel.py"
    text = channel.read_text(encoding="utf-8").replace('BUILD_CHANNEL = "production"', 'BUILD_CHANNEL = "source_development"')
    channel.write_text(text, encoding="utf-8")
    (root / "tests/test_stage104_developer_access.py").write_text('''import build_channel
from intelligence_engine.license_manager import LicenseManager, features_for_tier

def test_source_archive_requires_launcher_opt_in(monkeypatch):
    assert build_channel.BUILD_CHANNEL == "source_development"
    monkeypatch.delenv("D2PA_DEVELOPER_TEST_MODE", raising=False)
    assert not build_channel.is_developer_test_build()

def test_source_mode_requires_opt_in_and_is_not_frozen(monkeypatch):
    monkeypatch.setenv("D2PA_DEVELOPER_TEST_MODE", "1")
    assert build_channel.is_developer_test_build()
    monkeypatch.setattr(build_channel.sys, "frozen", True, raising=False)
    assert not build_channel.is_developer_test_build()

def test_production_marker_disables_test_access(monkeypatch):
    monkeypatch.setattr(build_channel, "BUILD_CHANNEL", "production")
    monkeypatch.setenv("D2PA_DEVELOPER_TEST_MODE", "1")
    assert not build_channel.is_developer_test_build()

def test_developer_test_marker(monkeypatch):
    monkeypatch.setattr(build_channel, "BUILD_CHANNEL", "developer_test")
    assert build_channel.is_developer_test_build()

def test_developer_access_has_no_paid_token(tmp_path):
    cache = tmp_path / "license.json"
    m = LicenseManager(cache, tmp_path / "device.json", developer_mode=True)
    assert m.entitlement.tier == "pro_plus"
    assert m.entitlement.status == "developer_test"
    assert m.entitlement.license_id is None and m.entitlement.expires_at is None
    assert set(m.entitlement.features) == set(features_for_tier("pro_plus"))
    assert all(m.allows(x) for x in features_for_tier("pro_plus"))
    assert not cache.exists()

def test_developer_mode_survives_refresh_and_clear(tmp_path):
    cache = tmp_path / "license.json"
    m = LicenseManager(cache, tmp_path / "device.json", developer_mode=True)
    assert m.refresh().status == "developer_test"
    m.clear()
    assert m.entitlement.status == "developer_test" and not cache.exists()

def test_production_retains_free_gates(tmp_path):
    m = LicenseManager(tmp_path / "license.json", tmp_path / "device.json")
    assert m.entitlement.tier == "free"
    assert m.allows("game_overlay") and m.allows("basic_draft")
    assert not m.allows("replay_analyzer") and not m.allows("team_workspace")
''', encoding="utf-8")
    print("Stage 104 patch applied with source-development marker")

if __name__ == "__main__":
    main()
