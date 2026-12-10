"""Bounded loopback-only receiver for named Overwolf GEP event envelopes."""
from __future__ import annotations
import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable


class OverwolfBridgeServer:
    def __init__(self, callback: Callable[[dict[str, Any]], None], host="127.0.0.1",
                 port=3011, *, max_payload_bytes=64_000, min_interval_seconds=0.05):
        if host not in {"127.0.0.1", "::1", "localhost"}:
            raise ValueError("Overwolf bridge must bind to loopback only")
        self.callback, self.host, self.port = callback, host, int(port)
        self.max_payload_bytes = max(1024, int(max_payload_bytes))
        self.min_interval_seconds = max(0.0, float(min_interval_seconds))
        self._lock = threading.Lock()
        self._last_event_at = 0.0
        self.server = self.thread = None

    @property
    def address(self):
        return self.server.server_address if self.server else None

    def start(self):
        if self.server:
            return True
        owner = self
        class Handler(BaseHTTPRequestHandler):
            server_version, sys_version = "Dota2PRO-OverwolfBridge", ""
            def _reply(self, status, length=0):
                self.send_response(status)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "close")
                self.send_header("Content-Length", str(length))
                self.end_headers()
            def do_OPTIONS(self):
                self._reply(204 if self.path == "/events" else 404)
            def do_POST(self):
                if self.path != "/events":
                    self._reply(404); return
                try:
                    if self.headers.get("Transfer-Encoding"):
                        self._reply(400); return
                    length = int(self.headers.get("Content-Length", "0"))
                    if length <= 0:
                        self._reply(400); return
                    if length > owner.max_payload_bytes:
                        self._reply(413); return
                    raw = self.rfile.read(length)
                    if len(raw) != length:
                        self._reply(400); return
                    event = json.loads(raw.decode("utf-8"))
                    if not isinstance(event, dict) or not isinstance(event.get("name"), str):
                        self._reply(400); return
                    if len(event["name"]) > 100 or "data" not in event:
                        self._reply(400); return
                    now = time.monotonic()
                    with owner._lock:
                        deliver = now - owner._last_event_at >= owner.min_interval_seconds
                        if deliver: owner._last_event_at = now
                    if deliver: owner.callback({"name": event["name"], "data": event["data"]})
                    self._reply(202 if deliver else 200)
                except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
                    self._reply(400)
                except (OSError, socket.timeout):
                    return
                except Exception:
                    self._reply(500)
            def log_message(self, *_args):
                return
        try:
            self.server = ThreadingHTTPServer((self.host, self.port), Handler)
            self.server.daemon_threads = True
            self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
            self.thread.start()
            return True
        except OSError:
            self.server = self.thread = None
            return False

    def stop(self):
        server, thread = self.server, self.thread
        self.server = self.thread = None
        if server:
            server.shutdown()
            server.server_close()
        if thread and thread.is_alive():
            thread.join(timeout=2.0)
