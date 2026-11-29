"""Lokale web-UI. Luistert enkel op 127.0.0.1."""
import json
import os
import logging
import threading
import time
import webbrowser
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from urllib.parse import parse_qs, urlparse

from pathlib import Path

from . import __version__, audit, body, fitio, garmin, paths, plan
from .ledger import Ledger

log = logging.getLogger("m2g")


class State:
    def __init__(self, prefer="auto"):
        self.lock = threading.Lock()
        self.ledger = Ledger()
        self.prefer = prefer
        self.uploader = garmin.GarminUploader()
        self.backend = garmin.make_backend(prefer, self.uploader)
        self.events = []          # meldingen voor de app: gevonden, geüpload, fout
        self.event_seq = 0
        self.next_check = None
        self.checking = False

    def add_event(self, kind, **data):
        self.event_seq += 1
        self.events = (self.events + [{"id": self.event_seq, "kind": kind,
                                       "at": datetime.now().isoformat(timespec="seconds"), **data}])[-50:]

    def refresh(self, prefer="auto"):
        self.backend = garmin.make_backend(prefer, self.uploader)


STATE: State = None
ALLOWED_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _d(v, default):
    return date.fromisoformat(v) if v else default


# Uitbreidingen (bv. Ridebase) registreren hier extra routes en een eigen frontend,
# zodat ze de sync-server hergebruiken zonder code te kopiëren.
EXTRA_GET = {}    # pad -> fn(handler, query: dict)
EXTRA_POST = {}   # pad -> fn(handler, body: dict)
FRONTEND = None   # fn(pad) -> (bytes, content-type) of None
APP_NAME = "mywhoosh-sync"   # naam in de opstartmelding; Ridebase zet hier zijn eigen naam
# Beveiligingskoppen op elk antwoord. Een app bovenop deze server mag CSP strenger zetten (Ridebase host zijn
# lettertypes zelf en laat niets van buiten toe).
CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
       "font-src 'self' https://fonts.gstatic.com; img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; "
       "base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
}
MAX_BODY = 31 * 1024 * 1024   # grootste FIT-bestand (30 MB) plus marge; groter wordt geweigerd vóór het lezen


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        log.debug(fmt, *args)

    # -- helpers --
    def _host_ok(self):
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
        return host in ALLOWED_HOSTS

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body, default=str).encode()
        self._status = code
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", CSP)
        for k, v in SECURITY_HEADERS.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            raise ValueError("te groot")
        return self.rfile.read(n) if n else b""

    def _json(self):
        try:
            return json.loads(self._body() or b"{}")
        except json.JSONDecodeError:
            return {}

    # -- routes --
    def do_GET(self):
        if not self._host_ok():
            audit.record("denied", method="GET", path=urlparse(self.path).path, reason="host")
            return self._send(403, {"error": "Alleen lokaal bereikbaar."})
        u = urlparse(self.path)
        if FRONTEND and not u.path.startswith("/api/"):
            hit = FRONTEND(u.path)
            if hit:
                return self._send(200, *hit)
        if u.path in EXTRA_GET:
            return EXTRA_GET[u.path](self, parse_qs(u.query))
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
        if u.path == "/api/body":
            q = parse_qs(u.query)
            d_to = _d(q.get("to", [None])[0], date.today())
            with STATE.lock:
                return self._send(200, body.summary(d_to, STATE.backend, STATE.ledger))
        if u.path == "/api/ride":
            key = parse_qs(u.query).get("key", [""])[0]
            ride = plan.scan().get(key)
            if not ride:
                return self._send(404, {"error": "Rit niet gevonden."})
            st = fitio.streams(fitio.read_fit(Path(ride["path"])))
            return self._send(200, st)
        if u.path == "/api/events":
            since = int(parse_qs(u.query).get("since", ["0"])[0] or 0)
            return self._send(200, {"events": [e for e in STATE.events if e["id"] > since],
                                    "last": STATE.event_seq, "next_check": STATE.next_check,
                                    "checking": STATE.checking, "every": STATE.every})
        if u.path == "/api/ledger":
            return self._send(200, STATE.ledger.all())
        return self._send(404, {"error": "Niet gevonden."})

    def do_POST(self):
        # Host-check tegen DNS-rebinding, eigen header tegen CSRF vanaf andere sites.
        path = urlparse(self.path).path
        if not self._host_ok() or self.headers.get("X-M2G") != "1":
            audit.record("denied", method="POST", path=path, reason="host" if not self._host_ok() else "csrf")
            return self._send(403, {"error": "Geweigerd."})
        if int(self.headers.get("Content-Length") or 0) > MAX_BODY:
            audit.record("denied", method="POST", path=path, reason="size")
            return self._send(413, {"error": "Te groot."})
        self._status = None
        try:
            return self._post()
        finally:
            # elke wijziging komt in het auditlog: welk pad en met welk resultaat, nooit de inhoud
            audit.record("change", method="POST", path=path, status=self._status or 500)

    def _post(self):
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
            if u.path == "/api/inbox":
                name = Path(self.headers.get("X-Filename") or "rit.fit").name
                if not name.lower().endswith((".fit", ".fit.gz")):
                    return self._send(400, {"error": f"{name} is geen FIT-bestand."})
                data = self._body()
                if not data or len(data) > 30 * 1024 * 1024:
                    return self._send(400, {"error": f"{name} is leeg of groter dan 30 MB."})
                safe = "".join(c for c in name if c.isalnum() or c in "._-")[:120] or "rit.fit"
                dest = paths.INBOX / "toegevoegd" / safe
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
                try:
                    summ = fitio.summarize(fitio.read_fit(dest))
                except Exception:
                    dest.unlink(missing_ok=True)
                    return self._send(400, {"error": f"{name} kon niet gelezen worden als FIT-bestand."})
                if not summ["start"]:
                    dest.unlink(missing_ok=True)
                    return self._send(400, {"error": f"{name} heeft geen starttijd."})
                return self._send(200, {"status": "ok", "key": plan.ride_key(summ["start"]),
                                        "start": summ["start"].astimezone().date().isoformat()})
            if u.path == "/api/mywhoosh/login":
                from . import mywhoosh_cloud as mc
                b = self._json()
                if not b.get("email") or not b.get("password"):
                    return self._send(400, {"error": "Vul je MyWhoosh e-mail en wachtwoord in."})
                mc.save_credentials(b["email"], b["password"])
                try:
                    mc.Client().login(force=True)
                except mc.MyWhooshError as e:
                    return self._send(400, {"error": str(e)})
                return self._send(200, {"status": "ok"})
            if u.path == "/api/mywhoosh/fetch":
                from datetime import datetime, timezone
                from . import mywhoosh_cloud as mc
                b = self._json()
                since = datetime.fromisoformat(b.get("from", date.today().isoformat())).replace(tzinfo=timezone.utc)
                try:
                    new = mc.fetch_new(since, plan.known_starts())
                except mc.MyWhooshBusy as e:
                    return self._send(409, {"error": str(e), "step": "login", "busy": True})
                except mc.MyWhooshError as e:
                    return self._send(502, {"error": str(e), "step": e.step})
                return self._send(200, {"status": "ok", "new": len(new)})
            if u.path in EXTRA_POST:
                return EXTRA_POST[u.path](self, self._json())
            if u.path == "/api/device":
                name = (self._json().get("name") or "").lower()
                f = paths.HOME / "device"
                if not name:
                    f.unlink(missing_ok=True)
                elif name in fitio.DEVICES:
                    paths.ensure_dirs()
                    f.write_text(name)
                else:
                    return self._send(400, {"error": "Onbekend toestel."})
                return self._send(200, {"status": "ok"})
            if u.path == "/api/personal-key":
                key = (self._json().get("key") or "").strip()
                if len(key) < 16 or any(c.isspace() for c in key):
                    return self._send(400, {"error": "Dit lijkt geen geldige key. Kopieer hem opnieuw uit Garmin Connect."})
                garmin.save_personal_key(key)
                reader = garmin.PersonalApiReader(key)
                try:
                    reader._token()  # meteen testen, de key zelf komt nooit terug naar de browser
                except garmin.PersonalApiError as e:
                    return self._send(400, {"error": str(e)})
                STATE.refresh()
                return self._send(200, {"status": "ok"})
            if u.path == "/api/login":
                b = self._json()
                r = STATE.uploader.login(b.get("email", ""), b.get("password", ""))
                if r == "needs_mfa":
                    return self._send(200, {"status": "needs_mfa"})
                STATE.refresh()
                return self._send(200, {"status": "ok"})
            if u.path == "/api/mfa":
                STATE.uploader.mfa(self._json().get("code", ""))
                STATE.refresh()
                return self._send(200, {"status": "ok"})
            if u.path == "/api/csv":
                data = self._body()
                paths.ensure_dirs()
                garmin.CSV_PATH.write_bytes(data)
                STATE.refresh("csv" if not garmin.read_personal_key() else "auto")
                return self._send(200, {"status": "ok"})
        except Exception as e:
            log.exception("API-fout")
            return self._send(500, {"error": str(e)[:400]})
        return self._send(404, {"error": "Niet gevonden."})


BUSY_RETRY = 20 * 60   # rijdt de gebruiker (MyWhoosh in gebruik), dan na 20 minuten opnieuw in plaats van na een uur


def _background(every, auto_upload, first_delay):
    """Elk uur stil controleren. Alleen bij een nieuwe rit of een fout komt er een melding."""
    from . import autorun
    time.sleep(first_delay)
    last_error = None
    while True:
        STATE.checking = True
        res = {}
        try:
            # ophalen buiten het slot (netwerk), uploaden binnen het slot (ledger)
            res = autorun.cycle(auto_upload=False)
            if auto_upload:
                with STATE.lock:
                    up = autorun.upload_new(backend=STATE.backend, ledger=STATE.ledger)
                if up is None:
                    res["error"] = res["error"] or "Garmin niet gekoppeld: niets automatisch geüpload."
                else:
                    res["uploaded"] = [r for r in up if r["status"] in ("uploaded", "exported")]
            if res["found"]:
                STATE.add_event("found", keys=res["found"], count=len(res["found"]))
            if res["uploaded"]:
                STATE.add_event("uploaded", keys=[r["key"] for r in res["uploaded"]], count=len(res["uploaded"]),
                                verify=[r.get("verify") for r in res["uploaded"]])
            # een fout maar één keer melden, niet elk uur opnieuw
            if res["error"] and res["error"] != last_error:
                STATE.add_event("error", message=res["error"])
            last_error = res["error"]
        except Exception as e:
            log.exception("Achtergrondcontrole mislukt")
            if str(e) != last_error:
                STATE.add_event("error", message=str(e)[:300])
            last_error = str(e)
        finally:
            STATE.checking = False
        wait = min(every * 3600, BUSY_RETRY) if res.get("busy") else every * 3600
        STATE.next_check = (datetime.now() + timedelta(seconds=wait)).isoformat(timespec="minutes")
        time.sleep(wait)


def local_alias():
    """Leesbaar adres zoals ridebase.localhost. Browsers sturen *.localhost altijd naar deze computer,
    zonder hosts-bestand, dus dit opent niets naar buiten."""
    name = "".join(c for c in APP_NAME.lower() if c.isalnum() or c == "-") or "app"
    alias = f"{name}.localhost"
    ALLOWED_HOSTS.add(alias)
    return alias


def serve(port=8787, open_browser=True, prefer="auto", every=1.0, auto_upload=False, first_delay=20):
    global STATE
    from . import envfile
    envfile.load()
    STATE = State(prefer)
    STATE.every = every if every and every > 0 else None
    if STATE.every:
        STATE.next_check = (datetime.now() + timedelta(seconds=first_delay)).isoformat(timespec="minutes")
        threading.Thread(target=_background, args=(STATE.every, auto_upload, first_delay),
                         daemon=True, name="achtergrond").start()
    # Standaard enkel deze computer. In Docker: M2G_BIND=0.0.0.0 en de poort op 127.0.0.1 publiceren.
    # Wil je de app vanaf een ander toestel openen, zet dan die hostnaam of dat IP in M2G_ALLOWED_HOSTS.
    bind = os.environ.get("M2G_BIND", "127.0.0.1")
    ALLOWED_HOSTS.update(h.strip().lower() for h in os.environ.get("M2G_ALLOWED_HOSTS", "").split(",") if h.strip())
    srv = ThreadingHTTPServer((bind, port), Handler)
    audit.record("start", app=APP_NAME, version=__version__, detail=f"bind {bind}")
    paths.harden_secrets()
    url = f"http://{local_alias()}:{port}/"
    print(f"{APP_NAME} draait op {url}  (ook http://127.0.0.1:{port}/, Ctrl+C om te stoppen)")
    if open_browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
