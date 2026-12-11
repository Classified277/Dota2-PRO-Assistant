from intelligence_engine.license_manager import Entitlement


def test_free_entitlement_without_expiry_has_status_label():
    entitlement = Entitlement(tier="free", status="free", expires_at=None)
    assert entitlement.status_label
    assert "действует до" not in entitlement.status_label


def test_entitlement_with_expiry_keeps_date_in_status_label():
    entitlement = Entitlement(tier="pro", status="active", expires_at=1_800_000_000)
    assert "действует до" in entitlement.status_label
