"""Stage 46: immutable and unique account-to-license ownership."""
from pathlib import Path
ROOT = Path(__file__).resolve().parent

store = ROOT / "license_server" / "subscription_store.py"
s = store.read_text(encoding="utf-8")
anchor = '''                if "license_id" not in columns:
                    db.execute("ALTER TABLE subscriptions ADD COLUMN license_id TEXT NOT NULL DEFAULT ''")
'''
addition = anchor + '''                db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS subscriptions_license_id_unique_idx
                    ON subscriptions(license_id) WHERE license_id <> ''""")
'''
if "subscriptions_license_id_unique_idx" not in s:
    if anchor not in s: raise SystemExit("Stage 46 SQLite ownership index anchor missing")
    s = s.replace(anchor, addition, 1)

old = '''        def transition(current):
            if event_type == "payment.succeeded":
'''
new = '''        def transition(current):
            if current and current.license_id and license_id and current.license_id != license_id:
                raise ValueError("account-to-license association is immutable")
            if event_type == "payment.succeeded":
'''
if new not in s:
    if old not in s: raise SystemExit("Stage 46 immutable association anchor missing")
    s = s.replace(old, new, 1)

old = '''        if not account_id or len(account_id) > 128 or not event_id or len(event_id) > 200:
            raise ValueError("invalid account or event identifier")
'''
new = '''        if (not isinstance(account_id, str) or not account_id or len(account_id) > 128
                or any(ch.isspace() or ord(ch) < 32 for ch in account_id)
                or not event_id or len(event_id) > 200):
            raise ValueError("invalid account or event identifier")
'''
if new not in s:
    if old not in s: raise SystemExit("Stage 46 account identifier validation anchor missing")
    s = s.replace(old, new, 1)
store.write_text(s, encoding="utf-8")

migration = ROOT / "license_server" / "migrations" / "0011_unique_subscription_license.sql"
if not migration.exists():
    migration.write_text(
        "CREATE UNIQUE INDEX subscriptions_license_id_unique_idx ON subscriptions(license_id) "
        "WHERE license_id IS NOT NULL AND license_id <> '';\n",
        encoding="utf-8",
    )

(ROOT / "STAGE46_LICENSE_OWNERSHIP_RU.md").write_text("""# Stage 46 — защита владения лицензией

- Один runtime license_id может принадлежать только одной записи подписки.
- Связь account_id → license_id неизменяема после первого успешного связывания.
- Отмена, возврат и продление не могут переназначить чужую лицензию.
- account_id отклоняет пробельные и управляющие символы.
- PostgreSQL использует частичный уникальный индекс в миграции 0011; SQLite dev/test — аналогичный индекс.
- Все проверки выполняются внутри транзакции; конфликт откатывает и запись платежного события, и обновление лицензии.
""", encoding="utf-8")
print("Stage 46 ownership protections applied.")
