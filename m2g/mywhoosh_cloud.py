"""MyWhoosh-cloud: ritten oplijsten en FIT-bestanden downloaden.

De API is onofficieel (afgeleid van marcelorodrigo/mywhoosh-to-garmin, GPL-3.0) en kan
veranderen. Daarom is alles wat kan verschuiven aanpasbaar en zelflerend:

1. Endpoints: per stap (login, lijst, download) een lijst kandidaten. De tool probeert eerst
   de laatste die werkte, dan de rest. Kandidaten komen uit:
     - de ingebouwde standaardwaarden hieronder,
     - ~/.mywhoosh-sync/endpoints.json (eigen aanpassing),
     - een manifest op internet (M2G_ENDPOINTS_URL, bv. het endpoints.json-bestand in de
       GitHub-repo). Breekt MyWhoosh iets, dan volstaat één aanpassing in dat bestand.
2. Velden: datum, id, bestands-id en de vorm van de lijst. Ook hier wordt de eerste kandidaat
   die een geldige waarde geeft onthouden en voortaan eerst geprobeerd.

Wat werkt, wordt bewaard in ~/.mywhoosh-sync/mywhoosh_state.json.
"""
import gzip
import json
import logging
import base64
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone

from . import paths

log = logging.getLogger("m2g")

DEFAULT_ENDPOINTS = {
    "login": [
        "https://services.mywhoosh.com/http-service/api/login",
    ],
    "list": [
        "https://service14.mywhoosh.com/v2/rider/profile/activities",
    ],
    "download": [
        "https://service14.mywhoosh.com/v2/rider/profile/download-activity-file",
    ],
}

# Kandidaat-velden, in startvolgorde. Wat werkt schuift vooraan.
FIELDS = {
    "date": ["date", "startTime", "createdAt", "startDate", "activityDate", "start_time", "dateTime"],
    "id": ["id", "_id", "activityId"],
    "file_id": ["activityFileId", "fileId", "file_id"],
    "duration": ["duration", "elapsedTime", "totalTime", "time"],
    "name": ["name", "title", "routeName", "activityName"],
}
# Waar de lijst in het antwoord kan zitten.
LIST_SHAPES = ["data.results", "data", "activities", "results", "rides", "rideHistory", "."]

STATE = paths.HOME / "mywhoosh_state.json"
ENDPOINTS_FILE = paths.HOME / "endpoints.json"
TOKEN_FILE = paths.HOME / "mywhoosh_token.json"
CLOUD_DIR = paths.HOME / "cloud"
UA = "MyWhoosh/5 (Android)"


# MyWhoosh laat maar één sessie tegelijk toe. Rijd je, dan weigert de login met deze boodschap.
BUSY_HINTS = ("already logged in", "another device")
# Een bewaard token hergebruiken tot het verloopt of MyWhoosh het weigert (401), zodat we zelden opnieuw inloggen.
# Het token is een JWT: de vervaldatum (exp) staat erin. Zonder exp valt dit terug op een vaste leeftijd.
TOKEN_MAX_AGE = 30 * 86400
# Loopt het token binnen deze marge af, dan vernieuwen we het op een moment dat MyWhoosh vrij is,
# zodat er niet net tijdens een rit opnieuw ingelogd moet worden.
RENEW_MARGIN = 3 * 86400


def _jwt_exp(token):
    """Vervaltijd (epoch) uit een JWT, of None als het geen leesbare JWT is. Leest alleen, controleert niets."""
    try:
        part = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
        exp = claims.get("exp")
        return float(exp) if isinstance(exp, (int, float)) else None
    except (IndexError, ValueError, AttributeError, TypeError):
        return None


def _token_left(tok):
    """Seconden geldigheid die een bewaard token nog heeft."""
    if not tok.get("token"):
        return 0
    exp = _jwt_exp(tok["token"])
    if exp is not None:
        return exp - time.time()
    return TOKEN_MAX_AGE - (time.time() - tok.get("ts", 0))


class _Busy(Exception):
    """Intern: de login botst met een actieve sessie. Geen endpointfout, dus niet de volgende proberen."""


class MyWhooshError(Exception):
    """Fout met de stap erbij (login, list, download), zodat de UI kan zeggen wat brak."""

    def __init__(self, step, message, tried=None):
        super().__init__(message)
        self.step, self.tried = step, tried or []


class MyWhooshBusy(MyWhooshError):
    """MyWhoosh is in gebruik op een ander toestel (meestal: je rijdt). Geen storing: later opnieuw proberen."""

    def __init__(self, message):
        super().__init__("login", message)


# ---------- opslag ----------
def _load(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _save_private(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def read_credentials():
    email = os.environ.get("MYWHOOSH_EMAIL")
    pw = os.environ.get("MYWHOOSH_PASSWORD")
    env = paths.HOME / ".env.local"
    if (not email or not pw) and env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            k, _, v = line.partition("=")
            k, v = k.strip(), v.strip().strip('"').strip("'")
            if k == "MYWHOOSH_EMAIL" and not email:
                email = v
            if k == "MYWHOOSH_PASSWORD" and not pw:
                pw = v
    return (email, pw) if email and pw else None


def save_credentials(email, password):
    env = paths.HOME / ".env.local"
    lines = []
    if env.exists():
        lines = [ln for ln in env.read_text(encoding="utf-8").splitlines()
                 if ln.partition("=")[0].strip() not in ("MYWHOOSH_EMAIL", "MYWHOOSH_PASSWORD")]
    lines += [f"MYWHOOSH_EMAIL={email.strip()}", f"MYWHOOSH_PASSWORD={password}"]
    env.parent.mkdir(parents=True, exist_ok=True)
    env.write_text("\n".join(lines) + "\n", encoding="utf-8")
    try:
        os.chmod(env, 0o600)
    except OSError:
        pass
    TOKEN_FILE.unlink(missing_ok=True)


# ---------- adaptieve volgorde ----------
class Adaptive:
    """Onthoudt per sleutel welke kandidaat werkte en probeert die voortaan eerst."""

    def __init__(self):
        self.state = _load(STATE, {})

    def order(self, key, candidates):
        best = self.state.get(key)
        seen, out = set(), []
        for c in ([best] if best else []) + list(candidates):
            k = json.dumps(c, sort_keys=True)
            if c is not None and k not in seen:
                seen.add(k)
                out.append(c)
        return out

    def remember(self, key, value):
        if self.state.get(key) != value:
            self.state[key] = value
            self.state[key + "_since"] = datetime.now().isoformat(timespec="seconds")
            _save_private(STATE, self.state)
            log.info("MyWhoosh: %s werkt nu met %s", key, value)

    def note_failure(self, step, message):
        self.state["last_failure"] = {"step": step, "message": message[:300],
                                      "at": datetime.now().isoformat(timespec="seconds")}
        _save_private(STATE, self.state)

    def clear_failure(self):
        if self.state.pop("last_failure", None) is not None:
            _save_private(STATE, self.state)


# ---------- waarden lezen ----------
def _get_path(obj, dotted):
    if dotted == ".":
        return obj
    for part in dotted.split("."):
        if not isinstance(obj, dict) or part not in obj:
            return None
        obj = obj[part]
    return obj


def parse_date(v):
    """Datum uit ISO-tekst, unix-seconden of -milliseconden. None als het geen geldige datum is."""
    if v is None or v == "":
        return None
    dt = None
    try:
        n = float(v)
        dt = datetime.fromtimestamp(n / 1000 if n > 1e11 else n, timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        s = str(v).strip().replace("Z", "+00:00")
        for cand in (s, s.replace(" ", "T")):
            try:
                dt = datetime.fromisoformat(cand)
                break
            except ValueError:
                continue
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)  # MyWhoosh-tijden zonder zone zijn UTC
    # plausibiliteit: geen rit van voor 2015 of uit de toekomst
    if not (datetime(2015, 1, 1, tzinfo=timezone.utc) <= dt <= datetime.now(timezone.utc) + timedelta(days=1)):
        return None
    return dt


VALIDATORS = {
    "date": parse_date,
    "id": lambda v: str(v) if v not in (None, "") else None,
    "file_id": lambda v: str(v) if v not in (None, "") else None,
    "duration": lambda v: float(v) if isinstance(v, (int, float)) and v > 0 else None,
    "name": lambda v: str(v) if isinstance(v, str) and v.strip() else None,
}


class Client:
    def __init__(self, opener=urllib.request.urlopen, manifest_url=None):
        self._open = opener
        self.ad = Adaptive()
        self.manifest_url = manifest_url if manifest_url is not None else os.environ.get("M2G_ENDPOINTS_URL")
        self.token = None
        self.whoosh_id = None
        self.device_id = self.ad.state.get("device_id") or str(uuid.uuid4())
        if "device_id" not in self.ad.state:
            self.ad.state["device_id"] = self.device_id
            _save_private(STATE, self.ad.state)
        self._manifest = None

    # --- endpoints: standaard + eigen bestand + manifest ---
    def _candidates(self, step, include_manifest=False):
        c = list(DEFAULT_ENDPOINTS.get(step, []))
        own = _load(ENDPOINTS_FILE, {})
        c = list(own.get(step, [])) + c
        if include_manifest:
            c = list(self._fetch_manifest().get(step, [])) + c
        return self.ad.order("endpoint_" + step, c)

    @staticmethod
    def _mywhoosh_url(u):
        """Alleen https naar mywhoosh.com of een subdomein: een gemanipuleerd manifest mag de login nergens anders heen sturen."""
        if not isinstance(u, str):
            return False
        p = urllib.parse.urlsplit(u)
        host = (p.hostname or "").lower()
        return (p.scheme == "https" and not p.username and not p.password
                and (host == "mywhoosh.com" or host.endswith(".mywhoosh.com")))

    def _fetch_manifest(self):
        if self._manifest is not None:
            return self._manifest
        self._manifest = {}
        if not self.manifest_url:
            return self._manifest
        try:
            with self._open(urllib.request.Request(self.manifest_url, headers={"User-Agent": "mywhoosh-sync"}),
                            timeout=15) as r:
                data = json.loads(r.read())
            if isinstance(data, dict):
                self._manifest = {k: [u for u in v if self._mywhoosh_url(u)]
                                  for k, v in data.items() if isinstance(v, list)}
                dropped = sum(1 for v in data.values() if isinstance(v, list) for u in v if not self._mywhoosh_url(u))
                if dropped:
                    log.warning("MyWhoosh: %d endpoint(s) in het manifest genegeerd (geen https://*.mywhoosh.com)", dropped)
                log.info("MyWhoosh: endpoint-manifest geladen (%s)", ", ".join(self._manifest))
        except Exception as e:
            log.warning("MyWhoosh: manifest niet bereikbaar: %s", e)
        return self._manifest

    def _post(self, url, payload, auth=True):
        headers = {"Content-Type": "application/json", "Accept": "application/json", "User-Agent": UA}
        if auth and self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers, method="POST")
        with self._open(req, timeout=30) as r:
            return json.loads(r.read() or b"null")

    def _try_step(self, step, call):
        """Probeer de kandidaten van een stap; daarna opnieuw met het manifest erbij."""
        tried, last = [], None
        for with_manifest in (False, True):
            for url in self._candidates(step, include_manifest=with_manifest):
                if url in tried:
                    continue
                tried.append(url)
                try:
                    result = call(url)
                except urllib.error.HTTPError as e:
                    if e.code == 401 and step != "login":
                        raise
                    last = f"{url}: HTTP {e.code}"
                    continue
                except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError, ValueError) as e:
                    last = f"{url}: {e}"
                    continue
                if result is not None:
                    self.ad.remember("endpoint_" + step, url)
                    return result
                last = f"{url}: onverwacht antwoord"
            if not self.manifest_url:
                break
        msg = {"login": "Inloggen bij MyWhoosh lukt niet meer",
               "list": "Ritten oplijsten bij MyWhoosh lukt niet meer",
               "download": "Een rit downloaden bij MyWhoosh lukt niet meer"}[step]
        self.ad.note_failure(step, f"{msg}. Laatste fout: {last}")
        raise MyWhooshError(step, f"{msg}. Laatste fout: {last}", tried)

    # --- stappen ---
    def login(self, force=False, mark_busy=True):
        if not force:
            tok = _load(TOKEN_FILE, {})
            if _token_left(tok) > 300:
                self.token, self.whoosh_id = tok["token"], tok.get("whoosh_id")
                return
        creds = read_credentials()
        if not creds:
            raise MyWhooshError("login", "Geen MyWhoosh-login ingesteld.")
        email, pw = creds

        def call(url):
            data = self._post(url, {"Username": email, "Password": pw, "Platform": "Android",
                                    "Action": 1001, "CorrelationId": str(uuid.uuid4()),
                                    "DeviceId": self.device_id, "Authorization": ""}, auth=False)
            if not isinstance(data, dict):
                return None
            token = data.get("AccessToken") or data.get("accessToken") or data.get("token")
            if not token:
                msg = str(data.get("Message") or "")
                if any(h in msg.lower() for h in BUSY_HINTS):
                    raise _Busy(msg)
                if data.get("Success") is False and msg:
                    raise ValueError(msg)
                return None
            return token, data.get("WhooshId") or data.get("whooshId") or data.get("userId")

        try:
            self.token, self.whoosh_id = self._try_step("login", call)
        except _Busy as e:
            # Niet doordrukken: een nieuwe login zou je rit op het andere toestel kunnen onderbreken.
            if not mark_busy:
                raise MyWhooshBusy("MyWhoosh is in gebruik op een ander toestel.") from e
            self.ad.state["busy_at"] = datetime.now().isoformat(timespec="seconds")
            _save_private(STATE, self.ad.state)
            raise MyWhooshBusy("MyWhoosh is in gebruik op een ander toestel, waarschijnlijk omdat je nu rijdt. "
                               "De rit wordt opgehaald zodra je klaar bent.") from e
        if self.ad.state.pop("busy_at", None) is not None:
            _save_private(STATE, self.ad.state)
        _save_private(TOKEN_FILE, {"token": self.token, "whoosh_id": self.whoosh_id, "ts": time.time()})

    def renew_if_due(self, margin=RENEW_MARGIN):
        """Token vernieuwen als het binnenkort verloopt. Lukt dat niet (je rijdt), dan blijft het oude gewoon geldig."""
        tok = _load(TOKEN_FILE, {})
        if not tok.get("token") or _jwt_exp(tok["token"]) is None or _token_left(tok) > margin:
            return False
        try:
            self.login(force=True, mark_busy=False)
            return True
        except MyWhooshBusy:
            return False

    def _with_auth(self, fn):
        try:
            return fn()
        except urllib.error.HTTPError as e:
            if e.code != 401:
                raise
            self.login(force=True)
            return fn()

    def _extract_list(self, data):
        for shape in self.ad.order("list_shape", LIST_SHAPES):
            v = _get_path(data, shape)
            if isinstance(v, list) and (not v or isinstance(v[0], dict)):
                if v:
                    self.ad.remember("list_shape", shape)
                return v
        return None

    def field(self, item, kind):
        """Eerste kandidaat-veld met een geldige waarde; die wordt voortaan eerst geprobeerd."""
        check = VALIDATORS[kind]
        for name in self.ad.order("field_" + kind, FIELDS[kind]):
            if name in item:
                v = check(item[name])
                if v is not None:
                    self.ad.remember("field_" + kind, name)
                    return v
        return None

    def list_page(self, page, limit=20):
        def call(url):
            data = self._post(url, {"page": page, "limit": limit, "sortDate": "DESC"})
            return self._extract_list(data)
        return self._with_auth(lambda: self._try_step("list", call))

    def activities(self, since: datetime, max_pages=10, limit=20):
        """Ritten sinds een datum, nieuwste eerst, met genormaliseerde velden."""
        out = []
        for page in range(1, max_pages + 1):
            items = self.list_page(page, limit)
            if not items:
                break
            older = False
            for it in items:
                start = self.field(it, "date")
                act = {"id": self.field(it, "id"), "file_id": self.field(it, "file_id"),
                       "start": start, "duration_s": self.field(it, "duration"),
                       "name": self.field(it, "name"), "raw_keys": sorted(it.keys())}
                if start and start < since:
                    older = True
                    continue
                out.append(act)
            if older or len(items) < limit:
                break
        self.ad.clear_failure()
        return out

    def download(self, act) -> bytes:
        if not act.get("file_id"):
            raise MyWhooshError("download", f"Rit {act.get('id')} heeft geen bestands-id.")

        def call(url):
            data = self._post(url, {"key": self.whoosh_id, "fileId": act["file_id"]})
            link = data.get("data") if isinstance(data, dict) else None
            if isinstance(link, dict):
                link = link.get("url") or link.get("downloadUrl")
            return link if isinstance(link, str) and link.startswith("https://") else None

        link = self._with_auth(lambda: self._try_step("download", call))
        with self._open(urllib.request.Request(link, headers={"User-Agent": UA}), timeout=60) as r:
            blob = r.read()
        if blob[:2] == b"\x1f\x8b":
            blob = gzip.decompress(blob)
        if len(blob) < 14 or blob[8:12] != b".FIT":
            self.ad.note_failure("download", "MyWhoosh gaf geen geldig FIT-bestand terug.")
            raise MyWhooshError("download", "MyWhoosh gaf geen geldig FIT-bestand terug.")
        return blob


# ---------- in de pipeline ----------
def fetch_new(since: datetime, known_starts, client=None):
    """Download ritten die nog niet lokaal staan naar ~/.mywhoosh-sync/cloud. Geeft nieuwe paden terug."""
    c = client or Client()
    c.login()
    acts = c.activities(since)
    # het token werkt nu; loopt het bijna af, dan nu vernieuwen in plaats van straks midden in een rit
    try:
        c.renew_if_due()
    except MyWhooshError as e:
        log.info("MyWhoosh: token vernieuwen lukte niet, het oude blijft: %s", e)
    CLOUD_DIR.mkdir(parents=True, exist_ok=True)
    new = []
    for a in acts:
        if a["start"] and any(abs((a["start"] - k).total_seconds()) <= 120 for k in known_starts):
            continue
        name = (a["start"].astimezone().strftime("%Y-%m-%d_%H%M%S") if a["start"] else f"id_{a['id']}") + ".fit"
        dest = CLOUD_DIR / name
        if dest.exists():
            continue
        try:
            dest.write_bytes(c.download(a))
            new.append(dest)
            log.info("MyWhoosh: %s gedownload", name)
        except MyWhooshError as e:
            log.warning("MyWhoosh: %s", e)
    return new


def _recent(iso, hours=3):
    try:
        return datetime.now() - datetime.fromisoformat(iso) < timedelta(hours=hours)
    except (TypeError, ValueError):
        return False


def status():
    st = _load(STATE, {})
    lf = st.get("last_failure")
    # oudere versies bewaarden "al ingelogd op een ander toestel" als storing; dat is het niet
    if lf and any(h in (lf.get("message") or "").lower() for h in BUSY_HINTS):
        st.pop("last_failure")
        _save_private(STATE, st)
    return {
        "configured": bool(read_credentials()),
        "last_failure": st.get("last_failure"),
        "busy": st.get("busy_at") if _recent(st.get("busy_at")) else None,
        "date_field": st.get("field_date"),
        "endpoints": {k: st.get("endpoint_" + k) for k in ("login", "list", "download")},
        "manifest": bool(os.environ.get("M2G_ENDPOINTS_URL")),
    }
