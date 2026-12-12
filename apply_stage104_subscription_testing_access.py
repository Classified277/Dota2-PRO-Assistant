from pathlib import Path
import argparse

def replace(path, old, new):
    p = Path(path)
    s = p.read_text(encoding="utf-8")
    if s.count(old) != 1:
        raise SystemExit(f"Stage104 patch anchor mismatch in {p}: {old[:80]!r}")
    p.write_text(s.replace(old, new, 1), encoding="utf-8")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True)
    root = Path(ap.parse_args().project)
    lm = root / "intelligence_engine/license_manager.py"
    replace(lm, '    "refresh_required": "Требуется онлайн-проверка лицензии",\n',
        '    "refresh_required": "Требуется онлайн-проверка лицензии",\n    "developer_test": "Полный доступ разработчика / тестирования (без оплаты)",\n')
    replace(lm, '    def __init__(self, cache_path, device_path, *, public_keys=None, clock=None):\n',
        '    def __init__(self, cache_path, device_path, *, public_keys=None, clock=None, developer_mode: bool = False):\n')
    replace(lm, '        self.clock = clock or time.time\n',
        '        self.clock = clock or time.time\n        # Build configuration only; never loaded from a user-editable license cache.\n        self.developer_mode = developer_mode is True\n')
    replace(lm, '        self._load_cached_license()\n\n    def _load_or_create_device_id',
        '        self._load_cached_license()\n        if self.developer_mode:\n            self._apply_developer_entitlement()\n\n    def _apply_developer_entitlement(self) -> Entitlement:\n        """Expose full test access without issuing or persisting a paid license."""\n        self.entitlement = Entitlement(tier="pro_plus", status="developer_test", license_id=None, expires_at=None, features=tuple(features_for_tier("pro_plus")))\n        return self.entitlement\n\n    def _load_or_create_device_id')
    replace(lm, '    def refresh(self) -> Entitlement:\n        return self._verify_current_token(persist=True)\n',
        '    def refresh(self) -> Entitlement:\n        if self.developer_mode:\n            return self._apply_developer_entitlement()\n        return self._verify_current_token(persist=True)\n')
    replace(lm, '        self.entitlement = Entitlement(features=tuple(features_for_tier("free")))\n\n    def claim_expiry_notice',
        '        self.entitlement = Entitlement(features=tuple(features_for_tier("free")))\n        if self.developer_mode:\n            self._apply_developer_entitlement()\n\n    def claim_expiry_notice')
    replace(lm, '    def allows(self, feature: str) -> bool:\n        return self.entitlement.allows(feature)\n',
        '    def allows(self, feature: str) -> bool:\n        if self.developer_mode:\n            return feature in FEATURE_MIN_TIER\n        return self.entitlement.allows(feature)\n')
    (root / "build_channel.py").write_text('''"""Build channel marker for safe local testing and production packaging."""
from __future__ import annotations
import os
import sys
BUILD_CHANNEL = "production"
def is_developer_test_build() -> bool:
    if BUILD_CHANNEL == "developer_test":
        return True
    return (BUILD_CHANNEL == "source_development"
        and os.environ.get("D2PA_DEVELOPER_TEST_MODE") == "1"
        and not getattr(sys, "frozen", False))
''', encoding="utf-8")
    app = root / "app.py"
    replace(app, 'from intelligence_engine.license_manager import LicenseManager\n',
        'from intelligence_engine.license_manager import LicenseManager\nfrom build_channel import is_developer_test_build\n')
    replace(app, '            LOCAL_DATA_DIR / "license_cache.json", LOCAL_DATA_DIR / "device_identity.json"\n',
        '            LOCAL_DATA_DIR / "license_cache.json", LOCAL_DATA_DIR / "device_identity.json",\n            developer_mode=is_developer_test_build(),\n')
    replace(app, 'f,fl=panel("ЛИЦЕНЗИЯ PRO / PRO+","Тариф повышается только по токену с серверной криптографической подписью. Локальная настройка тарифа не используется.")',
        'f,fl=panel("ЛИЦЕНЗИЯ PRO / PRO+","В тестовой сборке доступ разработчика предоставляется локально и не создаёт платную лицензию. В production доступ определяется только серверной криптографической подписью.")')
    replace(app, '            f"Текущий тариф: {entitlement.tier_label}\\n"\n',
        '            f"Режим сборки: {\'DEVELOPER / TEST\' if manager.developer_mode else \'PRODUCTION\'}\\n"\n            f"Текущий тариф: {entitlement.tier_label}\\n"\n')
    launcher = root / "launch_source.bat"
    replace(launcher, '".venv\\Scripts\\python.exe" app.py\n',
        'set "D2PA_DEVELOPER_TEST_MODE=1"\n".venv\\Scripts\\python.exe" app.py\n')
    (root / "tests/test_stage104_developer_access.py").write_text('''import build_channel
from intelligence_engine.license_manager import LicenseManager, features_for_tier

def test_production_is_safe_default():
    assert build_channel.BUILD_CHANNEL == "production"
    assert not build_channel.is_developer_test_build()

def test_source_mode_requires_opt_in_and_is_not_frozen(monkeypatch):
    monkeypatch.setattr(build_channel, "BUILD_CHANNEL", "source_development")
    monkeypatch.setenv("D2PA_DEVELOPER_TEST_MODE", "1")
    assert build_channel.is_developer_test_build()
    monkeypatch.setattr(build_channel.sys, "frozen", True, raising=False)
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
    (root / "STAGE104_SUBSCRIPTION_TESTING_ACCESS_RU.md").write_text("""# Stage 104 — Subscription & Testing Access

- Добавлен build-channel marker; безопасное значение по умолчанию — production.
- Source mode требует явного запуска через launch_source.bat и не работает в frozen EXE.
- CI может собрать отдельный developer_test EXE с полным PRO+ доступом.
- Developer/test entitlement не содержит license ID, срока действия или подписанного токена и не записывается как платная лицензия.
- Production сохраняет FREE baseline, проверку Ed25519, привязку к устройству, expiry и офлайн-период.
- Проверки: compileall, полный pytest, отдельные тесты developer/test и production gating.
- Реальные Windows/Dota проверки остаются отдельным пользовательским этапом.
""", encoding="utf-8")
    print("Stage 104 patch applied")

if __name__ == "__main__":
    main()
