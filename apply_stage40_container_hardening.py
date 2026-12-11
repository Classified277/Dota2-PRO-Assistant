"""Fail-closed Docker listener defaults for the Stage 40 license server."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent

dockerfile = ROOT / "license_server" / "Dockerfile"
lines = dockerfile.read_text(encoding="utf-8").splitlines()
filtered = []
for line in lines:
    if "LICENSE_SERVER_ACK_PUBLIC_BIND=YES" in line:
        if filtered and filtered[-1].rstrip().endswith("\\"):
            filtered[-1] = filtered[-1].rstrip()[:-1].rstrip()
        continue
    filtered.append(line)
if any("LICENSE_SERVER_ACK_PUBLIC_BIND=YES" in line for line in filtered):
    raise SystemExit("Refusing to keep an automatic public-bind acknowledgment in Dockerfile")
dockerfile.write_text("\n".join(filtered) + "\n", encoding="utf-8")

doc = ROOT / "license_server" / "DEPLOYMENT_RU.md"
doc_text = doc.read_text(encoding="utf-8")
note = (
    "Образ Docker намеренно **не** устанавливает `LICENSE_SERVER_ACK_PUBLIC_BIND`. "
    "Перед публичным bind переменная должна быть явно задана при запуске контейнера "
    "(`LICENSE_SERVER_ACK_PUBLIC_BIND=YES`) только после настройки HTTPS reverse proxy "
    "и сетевых правил. Без этого сервер завершит запуск с ошибкой."
)
if note not in doc_text:
    anchor = (
        "Публиковать только через HTTPS reverse proxy (например, Caddy/nginx/облачный load balancer). "
        "Не открывай порт контейнера напрямую в интернет без TLS и сетевых правил."
    )
    if anchor not in doc_text:
        raise SystemExit("Deployment documentation anchor missing")
    doc_text = doc_text.replace(anchor, anchor + "\n\n" + note, 1)
doc.write_text(doc_text, encoding="utf-8")

tests = ROOT / "tests" / "test_license_server_stage40.py"
test_text = tests.read_text(encoding="utf-8")
extra_tests = '''


def test_docker_image_does_not_auto_acknowledge_public_bind():
    dockerfile = (Path(__file__).parents[1] / "license_server" / "Dockerfile").read_text(encoding="utf-8")
    assert "LICENSE_SERVER_ACK_PUBLIC_BIND=YES" not in dockerfile


def test_server_refuses_public_bind_without_explicit_acknowledgment():
    import os
    import subprocess
    import sys
    root = Path(__file__).parents[1]
    env = os.environ.copy()
    env.pop("LICENSE_SERVER_ACK_PUBLIC_BIND", None)
    env["LICENSE_SERVER_HOST"] = "0.0.0.0"
    result = subprocess.run(
        [sys.executable, "-m", "license_server"], cwd=root, env=env,
        capture_output=True, text=True, timeout=10,
    )
    assert result.returncode != 0
    assert "Refusing public bind" in result.stderr + result.stdout
'''
if "def test_docker_image_does_not_auto_acknowledge_public_bind" not in test_text:
    tests.write_text(test_text + extra_tests, encoding="utf-8")
print("Stage 40 container public-bind safeguard applied.")
