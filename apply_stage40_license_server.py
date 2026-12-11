"""Stage 40 source-only bootstrap. Never embeds or handles production secrets."""
from pathlib import Path
import base64
import bz2
import hashlib
import io
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parent
PARTS = [ROOT / "stage40_bundle" / f"part{i:02}.txt" for i in range(1, 5)]
EXPECTED_SHA256 = "09fbbef3c0c065dce4416a96d32b3332db9094e5becd0e49c450f32a877f542e"
if any(not part.is_file() for part in PARTS):
    raise SystemExit("Stage 40 bundle parts are missing.")
encoded = "".join(part.read_text(encoding="ascii").strip() for part in PARTS)
try:
    raw = bz2.decompress(base64.b64decode(encoded, validate=True))
except Exception as exc:
    raise SystemExit(f"Stage 40 bundle decode failed: {type(exc).__name__}")
if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
    raise SystemExit("Stage 40 bundle integrity check failed.")
with zipfile.ZipFile(io.BytesIO(raw)) as archive:
    for name in archive.namelist():
        target = (ROOT / name).resolve()
        if ROOT not in target.parents:
            raise SystemExit(f"Unsafe path in Stage 40 bundle: {name}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(archive.read(name))
result = subprocess.run(
    [sys.executable, str(ROOT / "apply_stage40_client_patch.py")],
    cwd=ROOT,
    check=False,
)
if result.returncode:
    raise SystemExit(result.returncode)
print("Stage 40 license server and client integration applied.")
