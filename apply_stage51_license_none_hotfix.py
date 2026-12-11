from pathlib import Path

path = Path("intelligence_engine/license_manager.py")
source = path.read_text(encoding="utf-8")
old = '''        if self.expires_at > 0:
            date_label = " · действует до " + time.strftime("%d.%m.%Y", time.localtime(self.expires_at))
'''
new = '''        # Free/unactivated entitlements may legitimately have no expiry timestamp.
        if self.expires_at is not None and self.expires_at > 0:
            date_label = " · действует до " + time.strftime("%d.%m.%Y", time.localtime(self.expires_at))
'''
if new not in source:
    if old not in source:
        raise SystemExit("Expected Entitlement.status_label expiry check not found; refusing an unsafe patch.")
    source = source.replace(old, new, 1)
    path.write_text(source, encoding="utf-8")
print("Stage 51 license None-expiry hotfix applied.")
