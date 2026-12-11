"""Add integration tests for the Stage 42 runtime store and LicenseService selection."""
from pathlib import Path
import textwrap

ROOT = Path(__file__).resolve().parent
target = ROOT / "tests" / "test_license_server_stage42_runtime_store.py"
content = r'''
import os
from concurrent.futures import ThreadPoolExecutor

import pytest

from license_server.config import LicenseServerSettings
from license_server.postgres_backend import migrate
from license_server.postgres_store import PostgresLicenseStore
from license_server.service import LicenseService

pytestmark = pytest.mark.skipif(
    not os.getenv("LICENSE_SERVER_DATABASE_URL"),
    reason="PostgreSQL runtime-store tests require LICENSE_SERVER_DATABASE_URL",
)


def _settings(now):
    return LicenseServerSettings(
        database_path=":memory:",
        signing_key_id="stage42-runtime-test",
        signing_private_key=b"p" * 32,
        key_pepper=b"k" * 32,
        admin_token="a" * 48,
    )


def test_existing_license_service_runs_on_postgres_without_api_contract_changes():
    migrate()
    now = 2_000_000_000
    service = LicenseService(_settings(now), clock=lambda: now)
    assert isinstance(service.store, PostgresLicenseStore)

    created = service.create_license(
        tier="pro_plus", expires_at=now + 86400, max_devices=1, notes="stage42"
    )
    activated = service.activate(created["license_key"], "device-identifier-0001", "127.0.0.1")
    assert activated["tier"] == "pro_plus"
    assert activated["license_id"] == created["license_id"]

    refreshed = service.refresh(activated["token"], "device-identifier-0001", "127.0.0.1")
    assert refreshed["license_id"] == created["license_id"]

    released = service.deactivate(refreshed["token"], "device-identifier-0001", "127.0.0.1")
    assert released == {"deactivated": True}


def test_postgres_device_limit_is_serialized_for_concurrent_activations():
    migrate()
    now = 2_000_000_000
    store = PostgresLicenseStore(os.environ["LICENSE_SERVER_DATABASE_URL"], b"k" * 32)
    created = store.create_license(tier="pro", expires_at=now + 86400, max_devices=1, now=now)

    def bind(index):
        return PostgresLicenseStore(
            os.environ["LICENSE_SERVER_DATABASE_URL"], b"k" * 32
        ).bind_device(created["license_id"], f"device-{index:020d}", now)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(bind, (1, 2)))
    assert sorted(results) == ["bound", "device_limit"]


def test_postgres_rate_limit_is_atomic_and_scope_separated():
    migrate()
    store = PostgresLicenseStore(os.environ["LICENSE_SERVER_DATABASE_URL"], b"r" * 32)
    kwargs = {"limit": 2, "window_seconds": 60, "now": 2_000_000_000}
    assert store.consume_rate_limit("198.51.100.10", scope="activation", **kwargs)
    assert store.consume_rate_limit("198.51.100.10", scope="activation", **kwargs)
    assert not store.consume_rate_limit("198.51.100.10", scope="activation", **kwargs)
    assert store.consume_rate_limit("198.51.100.10", scope="refresh", **kwargs)


def test_postgres_revoke_invalidates_existing_device_binding():
    migrate()
    now = 2_000_000_000
    store = PostgresLicenseStore(os.environ["LICENSE_SERVER_DATABASE_URL"], b"v" * 32)
    created = store.create_license(tier="pro", expires_at=now + 86400, now=now)
    assert store.bind_device(created["license_id"], "device-revoke-00000001", now) == "bound"
    assert store.revoke_license(created["license_id"], now + 1) is True
    assert store.refresh_binding(created["license_id"], "device-revoke-00000001", now + 2) is None
    assert store.bind_device(created["license_id"], "device-revoke-00000002", now + 2) == "license_inactive"
'''
normalized = textwrap.dedent(content).lstrip()
if target.exists():
    if target.read_text(encoding="utf-8") != normalized:
        raise SystemExit("Stage 42 runtime-store test target already exists with different content")
else:
    target.write_text(normalized, encoding="utf-8")
print("Stage 42 runtime-store integration tests added.")
