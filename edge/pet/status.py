"""Bumble Q's current state for a panel on this computer: GET http://127.0.0.1:8091/state.json

Read-only, and it never holds what anyone said.
"""
from __future__ import annotations

import json
import logging
import os
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

log = logging.getLogger("status")
DASHBOARDS = ("http://localhost:3000", "http://127.0.0.1:3000")


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"  # on Windows two pets would share the port silently


def serve(state: Callable[[], dict], port: int) -> ThreadingHTTPServer | None:
    class Handler(BaseHTTPRequestHandler):
        timeout = 10

        def do_GET(self) -> None:
            # Other websites open in the same browser must not learn who is home.
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
            if host not in ("localhost", "127.0.0.1") or self.headers.get("Sec-Fetch-Site") == "cross-site":
                return self.send_error(403)
            if self.path != "/state.json":
                return self.send_error(404)
            body = json.dumps(state()).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Vary", "Origin")
            if self.headers.get("Origin") in DASHBOARDS:
                self.send_header("Access-Control-Allow-Origin", self.headers["Origin"])
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args) -> None:
            pass

    try:
        server = _Server(("127.0.0.1", port), Handler)
    except OSError as exc:  # the pet works without it
        log.warning("no status page on port %s: %s", port, type(exc).__name__)
        return None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
