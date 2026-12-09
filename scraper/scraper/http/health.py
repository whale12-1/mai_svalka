"""Health-эндпоинт на stdlib (без FastAPI/ASGI — минимум RAM)."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable


def start_health_server(
    port: int,
    state_provider: Callable[[], dict],
    ping_db: Callable[[], bool],
) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self) -> None:  # noqa: N802 — API stdlib
            if self.path not in ("/", "/health"):
                self.send_error(404)
                return
            try:
                payload = {"ok": True, "db": ping_db()}
                payload.update(state_provider() or {})
            except Exception as exc:  # noqa: BLE001
                payload = {"ok": False, "error": str(exc)}

            body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args) -> None:  # noqa: D401 — тишина в логах
            return

    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True, name="health").start()
    return server
