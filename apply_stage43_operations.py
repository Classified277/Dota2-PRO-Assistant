from pathlib import Path

ROOT = Path("license_server")
ROOT.mkdir(parents=True, exist_ok=True)
(ROOT / "ops.py").write_text(r'''"""Operational safety helpers for the Dota 2 PRO Assistant license service."""
from __future__ import annotations
import argparse, hashlib, json, os, shutil, sqlite3, subprocess, sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

def _sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()

def backup_sqlite(source, destination):
    source, destination = Path(source), Path(destination)
    if not source.is_file(): raise FileNotFoundError("SQLite source database not found")
    if source.resolve() == destination.resolve(): raise ValueError("Backup destination must differ from source")
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".partial")
    if temporary.exists(): temporary.unlink()
    try:
        src = sqlite3.connect(f"file:{source.resolve().as_posix()}?mode=ro", uri=True)
        try:
            if src.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                raise RuntimeError("Source SQLite integrity check failed")
            dst = sqlite3.connect(str(temporary))
            try:
                src.backup(dst); dst.commit()
                if dst.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                    raise RuntimeError("Backup SQLite integrity check failed")
            finally: dst.close()
        finally: src.close()
        os.replace(temporary, destination)
    except Exception:
        if temporary.exists(): temporary.unlink()
        raise
    return {"kind":"sqlite","created_at":datetime.now(timezone.utc).isoformat(),
            "path":str(destination),"size_bytes":destination.stat().st_size,
            "sha256":_sha256(destination),"integrity":"ok"}

def backup_postgres(database_url, destination):
    parsed = urlparse(database_url)
    if parsed.scheme not in ("postgres","postgresql") or not parsed.hostname:
        raise ValueError("A valid PostgreSQL URL is required")
    if parsed.hostname not in ("localhost","127.0.0.1","::1") and "sslmode=verify-full" not in parsed.query.lower():
        raise ValueError("Remote PostgreSQL backups require sslmode=verify-full")
    dump, restore = shutil.which("pg_dump"), shutil.which("pg_restore")
    if not dump or not restore: raise RuntimeError("pg_dump and pg_restore client tools are required")
    destination = Path(destination); destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".partial")
    if temporary.exists(): temporary.unlink()
    try:
        result = subprocess.run([dump,"--format=custom","--no-owner","--no-acl","--file",str(temporary),database_url],
                                env={**os.environ,"PGCONNECT_TIMEOUT":"10"},capture_output=True,text=True,timeout=900)
        if result.returncode: raise RuntimeError("pg_dump failed; check database connectivity and permissions")
        check = subprocess.run([restore,"--list",str(temporary)],capture_output=True,text=True,timeout=120)
        if check.returncode or "DATABASE" not in check.stdout.upper():
            raise RuntimeError("PostgreSQL backup archive verification failed")
        os.replace(temporary,destination)
    except Exception:
        if temporary.exists(): temporary.unlink()
        raise
    return {"kind":"postgresql","created_at":datetime.now(timezone.utc).isoformat(),
            "path":str(destination),"size_bytes":destination.stat().st_size,
            "sha256":_sha256(destination),"integrity":"pg_restore --list passed"}

def validate_production_environment(env=None):
    env = os.environ if env is None else env
    errors=[]
    if env.get("LICENSE_SERVER_ENV","").lower() != "production": errors.append("LICENSE_SERVER_ENV must be production")
    url=urlparse(env.get("LICENSE_SERVER_DATABASE_URL",""))
    if url.scheme not in ("postgres","postgresql") or not url.hostname:
        errors.append("LICENSE_SERVER_DATABASE_URL must point to PostgreSQL")
    elif url.hostname not in ("localhost","127.0.0.1","::1") and "sslmode=verify-full" not in url.query.lower():
        errors.append("Remote PostgreSQL requires sslmode=verify-full")
    if len(env.get("LICENSE_KEY_PEPPER","")) < 32: errors.append("LICENSE_KEY_PEPPER must contain at least 32 characters")
    if len(env.get("LICENSE_ADMIN_TOKEN","")) < 32: errors.append("LICENSE_ADMIN_TOKEN must contain at least 32 characters")
    key=env.get("LICENSE_SIGNING_PRIVATE_KEY_FILE","")
    if not key or not Path(key).is_file(): errors.append("LICENSE_SIGNING_PRIVATE_KEY_FILE must reference a provisioned key file")
    if env.get("LICENSE_SERVER_DEBUG","").lower() in ("1","true","yes","on"): errors.append("Debug mode must be disabled in production")
    if env.get("LICENSE_SERVER_ALLOW_INSECURE_HTTP","").lower() in ("1","true","yes","on"): errors.append("Insecure HTTP must be disabled in production")
    return errors

def main(argv=None):
    parser=argparse.ArgumentParser(description="License service operations")
    sub=parser.add_subparsers(dest="command",required=True)
    s=sub.add_parser("backup-sqlite"); s.add_argument("--source",required=True); s.add_argument("--destination",required=True)
    p=sub.add_parser("backup-postgres"); p.add_argument("--destination",required=True); p.add_argument("--database-url",default=os.environ.get("LICENSE_SERVER_DATABASE_URL"))
    sub.add_parser("check-production"); args=parser.parse_args(argv)
    try:
        if args.command=="backup-sqlite": result=backup_sqlite(args.source,args.destination)
        elif args.command=="backup-postgres":
            if not args.database_url: raise ValueError("Provide --database-url or LICENSE_SERVER_DATABASE_URL")
            result=backup_postgres(args.database_url,args.destination)
        else:
            errors=validate_production_environment()
            print(json.dumps({"ready":not errors,"errors":errors},ensure_ascii=False,indent=2))
            return 2 if errors else 0
        print(json.dumps(result,ensure_ascii=False,indent=2)); return 0
    except Exception as exc:
        print(f"Operation failed: {type(exc).__name__}: {exc}",file=sys.stderr); return 1

if __name__=="__main__": raise SystemExit(main())
''', encoding="utf-8")

Path("tests").mkdir(exist_ok=True)
Path("tests/test_license_server_stage43_ops.py").write_text(r'''import sqlite3
import pytest
from license_server.ops import backup_sqlite, validate_production_environment

def test_sqlite_backup_preserves_rows_and_integrity(tmp_path):
    source=tmp_path/"source.sqlite3"; target=tmp_path/"backup.sqlite3"
    with sqlite3.connect(source) as db:
        db.execute("CREATE TABLE licenses (id INTEGER PRIMARY KEY, key_hash TEXT NOT NULL)")
        db.execute("INSERT INTO licenses(key_hash) VALUES ('hash-value')")
    report=backup_sqlite(source,target)
    assert report["integrity"]=="ok" and report["sha256"]
    with sqlite3.connect(target) as db:
        assert db.execute("SELECT key_hash FROM licenses").fetchone()==("hash-value",)

def test_sqlite_backup_refuses_same_path(tmp_path):
    source=tmp_path/"source.sqlite3"; sqlite3.connect(source).close()
    with pytest.raises(ValueError): backup_sqlite(source,source)

def test_production_environment_fails_closed_without_secrets():
    errors=validate_production_environment({})
    assert any("LICENSE_SERVER_ENV" in x for x in errors)
    assert any("LICENSE_KEY_PEPPER" in x for x in errors)
    assert any("LICENSE_ADMIN_TOKEN" in x for x in errors)
    assert any("LICENSE_SIGNING_PRIVATE_KEY_FILE" in x for x in errors)

def test_remote_postgres_requires_verify_full(tmp_path):
    env={"LICENSE_SERVER_ENV":"production",
         "LICENSE_SERVER_DATABASE_URL":"postgresql://svc:secret@db.example.com/licenses",
         "LICENSE_KEY_PEPPER":"x"*40,"LICENSE_ADMIN_TOKEN":"y"*40,
         "LICENSE_SIGNING_PRIVATE_KEY_FILE":str(tmp_path/"missing.pem")}
    assert any("verify-full" in x for x in validate_production_environment(env))
''',encoding="utf-8")

Path("STAGE43_OPERATIONS_RU.md").write_text("""# Stage 43 — эксплуатационная защита сервера лицензий

## Добавлено
- backup-sqlite: согласованная SQLite-копия через Backup API, integrity_check исходника и копии, атомарное переименование и SHA-256.
- backup-postgres: pg_dump в custom format и проверка через pg_restore --list. Для удалённой БД обязателен sslmode=verify-full.
- check-production: fail-closed проверка PostgreSQL, TLS, pepper, admin token, файла приватного ключа подписи и отключённого debug/insecure HTTP.
- Ошибки не печатают значения секретов. Автоматическое восстановление и ротация ключей намеренно не выполняются.

## Перед реальным развёртыванием
1. Остановить License API на время резервного копирования SQLite.
2. Сделать копию базы и отдельно зашифрованную копию LICENSE_KEY_PEPPER; не менять pepper при миграции.
3. Для PostgreSQL использовать отдельные роли приложения и миграций, TLS verify-full, сетевые ACL и ограниченные права.
4. Приватный Ed25519 signing key хранить в KMS/HSM или секрет-хранилище; не помещать его в Git, ZIP, контейнер или логи. В репозитории остаётся только публичный ключ.
5. Регулярно проверять восстановление на отдельной тестовой БД. Не выполнять restore поверх production без отдельного подтверждения и проверенного плана отката.
6. Настроить шифрование резервных копий вне приложения, срок хранения, мониторинг и уведомления.

## Ограничения
Это операционный фундамент, а не заявление о production-ready коммерческом сервисе. Не добавлены платежи, webhooks, кабинет пользователя, KMS/HSM-интеграция и автоматическое восстановление.
""",encoding="utf-8")
print("Stage 43 files generated")
