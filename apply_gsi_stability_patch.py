import sys
from pathlib import Path

target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("app.py")
source = target.read_text(encoding="utf-8")

old_config = '''  "timeout" "5.0"
  "buffer" "0.1"
  "throttle" "0.1"'''
new_config = '''  "timeout" "2.0"
  "buffer" "1.0"
  "throttle" "1.0"'''
old_handler = '''        callback = self.callback
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                try:
                    length = min(int(self.headers.get("Content-Length", "0")), 2_000_000)
                    payload = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
                    if isinstance(payload, dict):
                        callback(payload)
                    self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
                except Exception:
                    self.send_response(400); self.end_headers()
            def log_message(self, *_args):
                return'''
new_handler = '''        callback = self.callback
        callback_lock = threading.Lock()
        last_callback_at = [0.0]
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                try:
                    raw_length = int(self.headers.get("Content-Length", "0"))
                    if raw_length < 0 or raw_length > 2_000_000:
                        self.send_response(413); self.end_headers()
                        return
                    raw = self.rfile.read(raw_length) if raw_length else b"{}"
                    # GSI can POST frequently. Limit parsing and Qt signal delivery
                    # to at most twice per second to keep the companion lightweight.
                    now = time.monotonic()
                    with callback_lock:
                        if now - last_callback_at[0] < 0.5:
                            self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
                            return
                        last_callback_at[0] = now
                    payload = json.loads(raw.decode("utf-8"))
                    if isinstance(payload, dict):
                        callback(payload)
                    self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
                except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
                    self.send_response(400); self.end_headers()
                except Exception:
                    self.send_response(500); self.end_headers()
            def log_message(self, *_args):
                return'''

if old_config not in source:
    raise SystemExit("Expected GSI configuration block was not found; source left unchanged.")
if old_handler not in source:
    raise SystemExit("Expected GSI HTTP handler was not found; source left unchanged.")
source = source.replace(old_config, new_config, 1)
source = source.replace(old_handler, new_handler, 1)
compile(source, str(target), "exec")
target.write_text(source, encoding="utf-8")
print("GSI stability patch applied and Python syntax verified.")
