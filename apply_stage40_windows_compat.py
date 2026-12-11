"""Stage 40 Windows compatibility fixes for server exceptions and DPAPI tests."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def replace_once(path: str, old: str, new: str) -> None:
    target = ROOT / path
    source = target.read_text(encoding="utf-8")
    if new in source:
        return
    if old not in source:
        raise SystemExit(f"Stage 40 compatibility patch anchor missing in {path}")
    target.write_text(source.replace(old, new, 1), encoding="utf-8")


replace_once(
    "license_server/service.py",
    "@dataclass(frozen=True)\nclass ServiceError(Exception):",
    "@dataclass\nclass ServiceError(Exception):",
)

test_import = "from intelligence_engine.secure_storage import load_json as load_secure_json\n"
test_path = ROOT / "tests/test_license_manager_online_stage40.py"
test_source = test_path.read_text(encoding="utf-8")
if test_import not in test_source:
    anchor = "from intelligence_engine.license_manager import LicenseManager, build_token_for_test\n"
    if anchor not in test_source:
        raise SystemExit("Stage 40 online-license test import anchor missing")
    test_source = test_source.replace(anchor, anchor + test_import, 1)
old_cache_read = 'cached = json.loads((manager.cache_path).read_text(encoding="utf-8"))'
new_cache_read = "cached = load_secure_json(manager.cache_path)"
if new_cache_read not in test_source:
    if old_cache_read not in test_source:
        raise SystemExit("Stage 40 DPAPI cache-test anchor missing")
    test_source = test_source.replace(old_cache_read, new_cache_read, 1)
test_path.write_text(test_source, encoding="utf-8")

changelog = ROOT / "CHANGELOG_STAGE40_LICENSE_SERVER_RU.md"
if changelog.is_file():
    text = changelog.read_text(encoding="utf-8")
    heading = "## Windows compatibility correction"
    if heading not in text:
        with changelog.open("a", encoding="utf-8") as handle:
            handle.write(
                "\n\n## Windows compatibility correction\n"
                "- `ServiceError` is a regular exception dataclass so Starlette can safely attach/clear tracebacks while converting expected API errors into HTTP responses.\n"
                "- The online-license test reads the cached entitlement through the secure-storage loader, which transparently decrypts DPAPI data on Windows; it no longer assumes the cache file is plaintext UTF-8 JSON.\n"
            )

print("Stage 40 Windows compatibility corrections applied.")
