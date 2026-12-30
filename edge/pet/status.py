"""Bumble Q's current state for a panel on this computer: GET http://127.0.0.1:8091/state.json

That page is read-only and never holds what anyone said. The owner's page uses /panel.json and
POST /do/<what>, which need a sign-in (see pet.panel).
"""
from __future__ import annotations

import json
import logging
import os
import socket
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from agent.control import Refused

log = logging.getLogger("status")
DASHBOARDS = tuple(os.environ.get("RV_DASHBOARDS", "http://localhost:3000 http://127.0.0.1:3000").split())
MAX_BODY = 10_000


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"  # on Windows two pets would share the port silently


class _Server6(_Server):
    address_family = socket.AF_INET6


def serve(state: Callable[[], dict], port: int, panel=None) -> ThreadingHTTPServer | None:
    class Handler(BaseHTTPRequestHandler):
        timeout = 10

        def do_GET(self) -> None:
            # Other websites open in the same browser must not learn who is home.
            if not self._here() or self.headers.get("Sec-Fetch-Site") == "cross-site":
                return self.send_error(403)
            if self.path == "/panel.json" and panel:
                return self._owner(write=False)
            if self.path != "/state.json":
                return self.send_error(404)
            self._answer(200, state())

        def do_OPTIONS(self) -> None:
            self._answer(204 if self._from_dashboard() else 403)

        def do_POST(self) -> None:
            if not panel or not self.path.startswith("/do/"):
                return self.send_error(404)
            self._owner(write=True)

        def _here(self) -> bool:
            return (self.headers.get("Host") or "").rsplit(":", 1)[0] in ("localhost", "127.0.0.1")

        def _from_dashboard(self) -> bool:
            return self._here() and self.headers.get("Origin") in DASHBOARDS

        def _owner(self, write: bool) -> None:
            try:
                if not self._from_dashboard():
                    raise Refused(403, "Open the dashboard on this computer.")
                size = int(self.headers.get("Content-Length") or 0)
                if not 0 <= size <= MAX_BODY:
                    raise Refused(413, "That is too long.")
                body = self.rfile.read(size)
                panel.check(self.headers.get("Cookie"), write)
                if not write:
                    return self._answer(200, panel.state())
                given = json.loads(body or b"{}")
                if not isinstance(given, dict):
                    raise ValueError
                panel.do(self.path.removeprefix("/do/"), given)
                self._answer(204)
            except Refused as exc:
                self._answer(exc.status, {"detail": str(exc)})
            except ValueError:
                self._answer(422, {"detail": "I could not read that."})
            except OSError as exc:
                log.warning("panel: %s", type(exc).__name__)
                self._answer(503, {"detail": "That did not work. Please try again."})

        def _answer(self, status: int, given: dict | None = None) -> None:
            body = b"" if given is None else json.dumps(given).encode()
            self.send_response(status)
            if body:
                self.send_header("Content-Type", "application/json")
            if status != 204:
                self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Vary", "Origin")
            if self.headers.get("Origin") in DASHBOARDS:
                self.send_header("Access-Control-Allow-Origin", self.headers["Origin"])
                self.send_header("Access-Control-Allow-Credentials", "true")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.end_headers()
            try:
                self.wfile.write(body)
            except ConnectionError:
                pass  # the page was closed

        def log_message(self, *_args) -> None:
            pass

    try:
        server = _Server(("127.0.0.1", port), Handler)
    except OSError as exc:  # the pet works without it
        log.warning("no status page on port %s: %s", port, type(exc).__name__)
        return None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:  # "localhost" is tried as ::1 first, and on Windows a refusal there costs 2 s
        threading.Thread(target=_Server6(("::1", server.server_address[1]), Handler).serve_forever, daemon=True).start()
    except OSError as exc:
        log.info("the status page has no IPv6 listener: %s", exc)
    return server
