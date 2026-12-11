"""Stage 42 source audit: expose real SQLite schema before any backend cut-over."""
from __future__ import annotations
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BASE = ROOT / "license_server"
if not BASE.is_dir():
    raise SystemExit("license_server source tree is missing")

print("=== STAGE 42 SQLITE SCHEMA AUDIT BEGIN ===")
found = 0
for path in sorted(BASE.rglob("*.py")):
    if any(part in {"__pycache__", ".venv"} for part in path.parts):
        continue
    try:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path))
    except (UnicodeDecodeError, SyntaxError):
        continue
    rel = path.relative_to(ROOT).as_posix()
    names = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if isinstance(node, ast.ClassDef):
                names.append("class " + node.name)
            else:
                names.append(("async " if isinstance(node, ast.AsyncFunctionDef) else "") +
                             "def " + node.name + "(" +
                             ", ".join(arg.arg for arg in node.args.args) + ")")
    if names:
        print("FILE", rel)
        for name in names:
            print("  ", name)
    for lineno, line in enumerate(source.splitlines(), 1):
        low = line.lower()
        if any(token in low for token in (
            "create table", "create index", "sqlite3.connect", "sqlite_connect",
            "schema_version", "pragma user_version", "insert into", "select ",
            "update ", "delete from", "begin immediate"
        )):
            print(f"SQLREF {rel}:{lineno}: {line.strip()[:300]}")
            found += 1
print("SQL references:", found)

for rel in ("license_server/store.py", "license_server/service.py", "license_server/config.py", "license_server/app.py"):
    path = ROOT / rel
    print(f"=== SOURCE {rel} BEGIN ===")
    if path.is_file():
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            print(f"{lineno:04d}: {line}")
    else:
        print("MISSING")
    print(f"=== SOURCE {rel} END ===")

print("=== STAGE 42 SQLITE SCHEMA AUDIT END ===")
