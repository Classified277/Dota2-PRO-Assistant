"""Apply the integrity-pinned Stage 41 License API source patch."""
from __future__ import annotations
import base64, hashlib, io, tarfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent
B64_PATH = ROOT / "stage41_source_patch_minimal.tar.gz.b64"
EXPECTED_SHA256 = "6d20be0e0ea72b73bb45445ecfb8885630dc319dc60a38bf0177fa9f855ef1b5"
raw = base64.b64decode(B64_PATH.read_text(encoding="ascii").strip(), validate=True)
actual = hashlib.sha256(raw).hexdigest()
if actual != EXPECTED_SHA256:
    raise SystemExit(f"Stage 41 patch integrity check failed: {actual}")
with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as archive:
    for item in archive.getmembers():
        rel = PurePosixPath(item.name)
        if rel.is_absolute() or ".." in rel.parts or not item.isfile():
            raise SystemExit("Unsafe entry in Stage 41 patch archive")
        stream = archive.extractfile(item)
        if stream is None:
            raise SystemExit("Unreadable Stage 41 patch entry")
        target = ROOT.joinpath(*rel.parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(stream.read())
print("Stage 41 License API hardening applied; archive SHA-256 verified.")
