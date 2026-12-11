"""Stage 45: link signed subscription events to runtime license entitlements."""
from pathlib import Path
ROOT = Path(__file__).resolve().parent

def patch(path, old, new, label):
    p = ROOT / path
    s = p.read_text(encoding="utf-8")
    if new in s:
        return
    if old not in s:
        raise SystemExit("Stage 45 anchor missing: " + label)
    p.write_text(s.replace(old, new, 1), encoding="utf-8")

# Preserve the runtime license association through cancellation and revocation.
patch("license_server/subscriptions.py",
      'return Subscription(subscription.tier, SubscriptionStatus.REVOKED,\n                        subscription.expires_at, subscription.subscription_id)',
      'return Subscription(subscription.tier, SubscriptionStatus.REVOKED,\n                        subscription.expires_at, subscription.subscription_id, subscription.license_id)',
      "revocation preserves license id")
patch("license_server/subscriptions.py",
      'return Subscription(subscription.tier, SubscriptionStatus.CANCEL_AT_PERIOD_END,\n                        subscription.expires_at, subscription.subscription_id)',
      'return Subscription(subscription.tier, SubscriptionStatus.CANCEL_AT_PERIOD_END,\n                        subscription.expires_at, subscription.subscription_id, subscription.license_id)',
      "cancellation preserves license id")

patch("license_server/subscriptions.py",
      '    subscription_id: str = ""\n',
      '    subscription_id: str = ""\n    license_id: str = ""\n',
      "subscription license id")

p = ROOT / "license_server" / "subscription_store.py"
s = p.read_text(encoding="utf-8")
s = s.replace(
    "                    expires_at INTEGER NOT NULL, subscription_id TEXT NOT NULL DEFAULT '',\n                    updated_at INTEGER NOT NULL)",
    "                    expires_at INTEGER NOT NULL, subscription_id TEXT NOT NULL DEFAULT '',\n                    license_id TEXT NOT NULL DEFAULT '', updated_at INTEGER NOT NULL)", 1)
anchor = '                db.execute("""CREATE TABLE IF NOT EXISTS subscription_payment_events ('
compat = '''                columns = {row[1] for row in db.execute("PRAGMA table_info(subscriptions)")}
                if "license_id" not in columns:
                    db.execute("ALTER TABLE subscriptions ADD COLUMN license_id TEXT NOT NULL DEFAULT ''")
'''
if compat.strip() not in s:
    if anchor not in s: raise SystemExit("Stage 45 SQLite migration anchor missing")
    s = s.replace(anchor, compat + anchor, 1)

s = s.replace("SELECT tier,status,expires_at,subscription_id FROM subscriptions WHERE account_id=?",
              "SELECT tier,status,expires_at,subscription_id,license_id FROM subscriptions WHERE account_id=?")
s = s.replace("SELECT tier,status,expires_at,subscription_id FROM subscriptions WHERE account_id=%s",
              "SELECT tier,status,expires_at,subscription_id,license_id FROM subscriptions WHERE account_id=%s")
s = s.replace("return Subscription(row[0], SubscriptionStatus(row[1]), int(row[2]), row[3])",
              "return Subscription(row[0], SubscriptionStatus(row[1]), int(row[2]), row[3], row[4] or '')", 1)

s = s.replace("INSERT INTO subscriptions(account_id,tier,status,expires_at,subscription_id,updated_at)\n                    VALUES(?,?,?,?,?,?) ON CONFLICT(account_id) DO UPDATE SET",
              "INSERT INTO subscriptions(account_id,tier,status,expires_at,subscription_id,license_id,updated_at)\n                    VALUES(?,?,?,?,?,?,?) ON CONFLICT(account_id) DO UPDATE SET", 1)
s = s.replace("subscription_id=excluded.subscription_id,updated_at=excluded.updated_at",
              "subscription_id=excluded.subscription_id,license_id=excluded.license_id,updated_at=excluded.updated_at", 1)
s = s.replace("subscription.expires_at, subscription.subscription_id, now))",
              "subscription.expires_at, subscription.subscription_id, subscription.license_id, now))", 1)
s = s.replace("INSERT INTO subscriptions(account_id,tier,status,expires_at,subscription_id,updated_at)\n                    VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT(account_id) DO UPDATE SET",
              "INSERT INTO subscriptions(account_id,tier,status,expires_at,subscription_id,license_id,updated_at)\n                    VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(account_id) DO UPDATE SET", 1)
s = s.replace("subscription_id=EXCLUDED.subscription_id,updated_at=EXCLUDED.updated_at",
              "subscription_id=EXCLUDED.subscription_id,license_id=EXCLUDED.license_id,updated_at=EXCLUDED.updated_at", 1)
s = s.replace("subscription.expires_at, subscription.subscription_id, now))",
              "subscription.expires_at, subscription.subscription_id, subscription.license_id, now))", 1)

old_sig = '''    def apply_provider_event(self, *, event_id: str, raw_payload: bytes, account_id: str,
                             event_type: str, now: int, tier: str | None = None,
                             period_seconds: int | None = None,
                             subscription_id: str = "") -> tuple[bool, Subscription | None]:
'''
new_sig = '''    def apply_provider_event(self, *, event_id: str, raw_payload: bytes, account_id: str,
                             event_type: str, now: int, tier: str | None = None,
                             period_seconds: int | None = None,
                             subscription_id: str = "", license_id: str = "") -> tuple[bool, Subscription | None]:
'''
if old_sig not in s: raise SystemExit("Stage 45 event signature missing")
s = s.replace(old_sig, new_sig, 1)

old = '''                base = max(now, current.expires_at) if current else now
                return Subscription(tier, SubscriptionStatus.ACTIVE, base + period_seconds,
                                    subscription_id or (current.subscription_id if current else ""))
'''
new = '''                base = max(now, current.expires_at) if current else now
                linked = license_id or (current.license_id if current else "")
                if not linked or len(linked) > 128:
                    raise ValueError("payment.succeeded requires a pre-provisioned license_id")
                return Subscription(tier, SubscriptionStatus.ACTIVE, base + period_seconds,
                                    subscription_id or (current.subscription_id if current else ""), linked)
'''
if old not in s: raise SystemExit("Stage 45 payment transition missing")
s = s.replace(old, new, 1)
s = s.replace("return Subscription(current.tier, SubscriptionStatus.EXPIRED,\n                                    current.expires_at, current.subscription_id)",
              "return Subscription(current.tier, SubscriptionStatus.EXPIRED,\n                                    current.expires_at, current.subscription_id, current.license_id)", 1)

# Atomically synchronize the actual runtime license in the same database transaction.
sqlite_anchor = '''                    updated = transition(current)
                    db.execute("INSERT INTO subscription_payment_events(event_id,payload_sha256,processed_at) VALUES(?,?,?)",
'''
sqlite_code = '''                    updated = transition(current)
                    if event_type in {"payment.succeeded", "subscription.expired",
                                      "payment.refunded", "payment.chargeback", "subscription.revoked"}:
                        exists = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='runtime_licenses'").fetchone()
                        if not exists:
                            raise RuntimeError("runtime_licenses is missing; payment webhook fails closed")
                        license_row = db.execute("SELECT status FROM runtime_licenses WHERE license_id=?",
                                                 (updated.license_id,)).fetchone()
                        if not license_row:
                            raise ValueError("subscription references an unknown runtime license")
                        if event_type == "payment.succeeded":
                            if license_row[0] != "active": raise ValueError("cannot renew a revoked runtime license")
                            db.execute("UPDATE runtime_licenses SET tier=?,expires_at=? WHERE license_id=?",
                                       (updated.tier, updated.expires_at, updated.license_id))
                        elif event_type in {"payment.refunded", "payment.chargeback", "subscription.revoked"}:
                            db.execute("UPDATE runtime_licenses SET status='revoked',revoked_at=? WHERE license_id=?",
                                       (now, updated.license_id))
                        else:
                            db.execute("UPDATE runtime_licenses SET expires_at=MIN(expires_at,?) WHERE license_id=?",
                                       (now, updated.license_id))
                    db.execute("INSERT INTO subscription_payment_events(event_id,payload_sha256,processed_at) VALUES(?,?,?)",
'''
if sqlite_anchor not in s: raise SystemExit("Stage 45 SQLite atomic update anchor missing")
s = s.replace(sqlite_anchor, sqlite_code, 1)

pg_anchor = '''                updated = transition(current)
                db.execute("INSERT INTO subscription_payment_events(event_id,payload_sha256,processed_at) VALUES(%s,%s,%s)",
'''
pg_code = '''                updated = transition(current)
                if event_type in {"payment.succeeded", "subscription.expired",
                                  "payment.refunded", "payment.chargeback", "subscription.revoked"}:
                    license_row = db.execute(
                        "SELECT status FROM runtime_licenses WHERE license_id=%s FOR UPDATE",
                        (updated.license_id,),
                    ).fetchone()
                    if not license_row: raise ValueError("subscription references an unknown runtime license")
                    if event_type == "payment.succeeded":
                        if license_row[0] != "active": raise ValueError("cannot renew a revoked runtime license")
                        db.execute("UPDATE runtime_licenses SET tier=%s,expires_at=%s WHERE license_id=%s",
                                   (updated.tier, updated.expires_at, updated.license_id))
                    elif event_type in {"payment.refunded", "payment.chargeback", "subscription.revoked"}:
                        db.execute("UPDATE runtime_licenses SET status='revoked',revoked_at=%s WHERE license_id=%s",
                                   (now, updated.license_id))
                    else:
                        db.execute("UPDATE runtime_licenses SET expires_at=LEAST(expires_at,%s) WHERE license_id=%s",
                                   (now, updated.license_id))
                db.execute("INSERT INTO subscription_payment_events(event_id,payload_sha256,processed_at) VALUES(%s,%s,%s)",
'''
if pg_anchor not in s: raise SystemExit("Stage 45 PostgreSQL atomic update anchor missing")
s = s.replace(pg_anchor, pg_code, 1)

s = s.replace("SELECT tier,status,expires_at,subscription_id FROM subscriptions\n                    WHERE account_id=%s FOR UPDATE",
              "SELECT tier,status,expires_at,subscription_id,license_id FROM subscriptions\n                    WHERE account_id=%s FOR UPDATE")
s = s.replace("Subscription(row[0], SubscriptionStatus(row[1]), int(row[2]), row[3]) if row else None",
              "Subscription(row[0], SubscriptionStatus(row[1]), int(row[2]), row[3], row[4] or '') if row else None")

s = s.replace("INSERT INTO subscriptions(account_id,tier,status,expires_at,subscription_id,updated_at)\n                        VALUES(?,?,?,?,?,?) ON CONFLICT(account_id) DO UPDATE SET",
              "INSERT INTO subscriptions(account_id,tier,status,expires_at,subscription_id,license_id,updated_at)\n                        VALUES(?,?,?,?,?,?,?) ON CONFLICT(account_id) DO UPDATE SET", 1)
s = s.replace("subscription_id=excluded.subscription_id,updated_at=excluded.updated_at",
              "subscription_id=excluded.subscription_id,license_id=excluded.license_id,updated_at=excluded.updated_at", 1)
s = s.replace("(account_id, updated.tier, updated.status.value, updated.expires_at, updated.subscription_id, now))",
              "(account_id, updated.tier, updated.status.value, updated.expires_at, updated.subscription_id, updated.license_id, now))", 1)
s = s.replace("INSERT INTO subscriptions(account_id,tier,status,expires_at,subscription_id,updated_at)\n                    VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT(account_id) DO UPDATE SET",
              "INSERT INTO subscriptions(account_id,tier,status,expires_at,subscription_id,license_id,updated_at)\n                    VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(account_id) DO UPDATE SET", 1)
s = s.replace("subscription_id=EXCLUDED.subscription_id,updated_at=EXCLUDED.updated_at",
              "subscription_id=EXCLUDED.subscription_id,license_id=EXCLUDED.license_id,updated_at=EXCLUDED.updated_at", 1)
s = s.replace("(account_id, updated.tier, updated.status.value, updated.expires_at, updated.subscription_id, now))",
              "(account_id, updated.tier, updated.status.value, updated.expires_at, updated.subscription_id, updated.license_id, now))", 1)
p.write_text(s, encoding="utf-8")

migration = ROOT / "license_server" / "migrations" / "0010_subscription_license_link.sql"
if not migration.exists():
    migration.write_text(
        "ALTER TABLE subscriptions ADD COLUMN license_id TEXT;\n"
        "ALTER TABLE subscriptions ADD CONSTRAINT subscriptions_runtime_license_fk "
        "FOREIGN KEY (license_id) REFERENCES runtime_licenses(license_id) ON DELETE RESTRICT;\n"
        "CREATE INDEX subscriptions_license_id_idx ON subscriptions(license_id);\n",
        encoding="utf-8")

patch("license_server/subscription_service.py",
      '            subscription_id=payload.get("subscription_id", ""),\n',
      '            subscription_id=payload.get("subscription_id", ""),\n            license_id=payload.get("license_id", ""),\n',
      "webhook forwards license id")

# Make the existing SQLite webhook test use a real test runtime-license record.
test = ROOT / "tests" / "test_license_server_stage44_store.py"
if test.is_file():
    t = test.read_text(encoding="utf-8")
    old = '''    store=SubscriptionStore(sqlite_path=str(tmp_path/"lifecycle.sqlite3")); store.initialize()
    secret=b"w"*32; service=SubscriptionLifecycleService(store,secret)
'''
    new = '''    store=SubscriptionStore(sqlite_path=str(tmp_path/"lifecycle.sqlite3")); store.initialize()
    import sqlite3
    with sqlite3.connect(store.sqlite_path) as db:
        db.execute("CREATE TABLE runtime_licenses (license_id TEXT PRIMARY KEY, tier TEXT, status TEXT, expires_at INTEGER, revoked_at INTEGER)")
        db.execute("INSERT INTO runtime_licenses VALUES ('lic-test','pro','active',0,NULL)")
    secret=b"w"*32; service=SubscriptionLifecycleService(store,secret)
'''
    if old in t and new not in t: t = t.replace(old, new, 1)
    t = t.replace('"period_seconds":30*86400,"subscription_id":"sub-2"}',
                  '"period_seconds":30*86400,"subscription_id":"sub-2","license_id":"lic-test"}', 1)
    test.write_text(t, encoding="utf-8")

(ROOT / "STAGE45_LICENSE_ENTITLEMENT_LINK_RU.md").write_text("""# Stage 45 — связь подписки с реальной лицензией

- Подписка хранит license_id; PostgreSQL проверяет внешний ключ на runtime_licenses.
- Подписанный payment.succeeded обязан содержать account_id, license_id, tier и оплаченный период.
- Запись события, обновление подписки и изменение runtime_licenses выполняются в одной транзакции.
- Продление обновляет тариф и срок настоящей лицензии; приложение получит новые права при следующем штатном обновлении подписанного токена.
- Refund/chargeback/revocation немедленно отзывает связанную runtime-лицензию.
- Expiry сокращает срок до текущего времени; отмена в конце периода сохраняет доступ до исходной даты.
- Повторные события идемпотентны, конфликтующий payload отклоняется.

## Ограничения
Первая лицензия должна быть заранее выпущена администратором; webhook не генерирует и не раскрывает лицензионный ключ. Автоматическая выдача и безопасная доставка ключа — следующий этап. Для production использовать PostgreSQL и миграции до 0010. Реальный Stripe/PayPal checkout, проверка формата подписи конкретного провайдера, кабинет и email-доставка пока не подключены.
""", encoding="utf-8")
print("Stage 45 patch applied.")
