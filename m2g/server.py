"""Lokale web-UI. Luistert enkel op 127.0.0.1."""
import json
import logging
import threading
import webbrowser
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from urllib.parse import parse_qs, urlparse

from . import garmin, paths, plan
from .ledger import Ledger

log = logging.getLogger("m2g")


class State:
    def __init__(self, prefer="auto"):
        self.lock = threading.Lock()
        self.ledger = Ledger()
        self.prefer = prefer
        self.backend = garmin.make_backend(prefer)
        self.pending_login = None  # GarthBackend tijdens MFA


STATE: State = None


def _d(v, default):
    return date.fromisoformat(v) if v else default


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        log.debug(fmt, *args)

    # -- helpers --
    def _host_ok(self):
        host = (self.headers.get("Host") or "").split(":")[0]
        return host in ("127.0.0.1", "localhost")

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def _json(self):
        try:
            return json.loads(self._body() or b"{}")
        except json.JSONDecodeError:
            return {}

    # -- routes --
    def do_GET(self):
        if not self._host_ok():
            return self._send(403, {"error": "Alleen lokaal bereikbaar."})
        u = urlparse(self.path)
        if u.path in ("/", "/index.html"):
            html = resources.files("m2g").joinpath("static/index.html").read_bytes()
            return self._send(200, html, "text/html; charset=utf-8")
        if u.path == "/api/plan":
            q = parse_qs(u.query)
            today = date.today()
            d_from = _d(q.get("from", [None])[0], today.replace(day=1))
            d_to = _d(q.get("to", [None])[0], today)
            with STATE.lock:
                return self._send(200, plan.build_plan(d_from, d_to, STATE.backend, STATE.ledger))
        if u.path == "/api/ledger":
            return self._send(200, STATE.ledger.all())
        return self._send(404, {"error": "Niet gevonden."})

    def do_POST(self):
        # Host-check tegen DNS-rebinding, eigen header tegen CSRF vanaf andere sites.
        if not self._host_ok() or self.headers.get("X-M2G") != "1":
            return self._send(403, {"error": "Geweigerd."})
        u = urlparse(self.path)
        try:
            if u.path == "/api/execute":
                b = self._json()
                with STATE.lock:
                    res = plan.execute(set(b.get("keys", [])), date.fromisoformat(b["from"]),
                                       date.fromisoformat(b["to"]), STATE.backend, STATE.ledger)
                return self._send(200, {"results": res})
            if u.path == "/api/mark":
                b = self._json()
                if b.get("action") == "ignore":
                    STATE.ledger.set(b["key"], "ignored", detail="Handmatig genegeerd")
                elif b.get("action") == "uploaded":
                    STATE.ledger.set(b["key"], "uploaded", detail="Handmatig als geüpload gemarkeerd")
                elif b.get("action") == "reset":
                    STATE.ledger.forget(b["key"])
                return self._send(200, {"ok": True})
            if u.path == "/api/login":
                b = self._json()
                g = garmin.GarthBackend()
                r = g.login(b.get("email", ""), b.get("password", ""))
                if r == "needs_mfa":
                    STATE.pending_login = g
                    return self._send(200, {"status": "needs_mfa"})
                STATE.backend = g
                return self._send(200, {"status": "ok"})
            if u.path == "/api/mfa":
                g = STATE.pending_login
                if not g:
                    return self._send(400, {"error": "Start de login opnieuw."})
                g.mfa(self._json().get("code", ""))
                STATE.backend, STATE.pending_login = g, None
                return self._send(200, {"status": "ok"})
            if u.path == "/api/csv":
                data = self._body()
                paths.ensure_dirs()
                garmin.CSV_PATH.write_bytes(data)
                STATE.backend = garmin.CsvBackend()
                return self._send(200, {"status": "ok"})
            if u.path == "/api/backend":
                STATE.backend = garmin.make_backend(self._json().get("prefer", "auto"))
                return self._send(200, {"status": "ok", "backend": STATE.backend.name})
        except Exception as e:
            log.exception("API-fout")
            return self._send(500, {"error": str(e)[:400]})
        return self._send(404, {"error": "Niet gevonden."})


def serve(port=8787, open_browser=True, prefer="auto"):
    global STATE
    STATE = State(prefer)
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}/"
    print(f"mywhoosh-sync draait op {url}  (Ctrl+C om te stoppen)")
    if open_browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
