"""Garmin-koppeling, gesplitst in lezen en uploaden.

Lezen (wat staat er al in Garmin?)
  PersonalApiReader   Officiële Garmin Personal API. Alleen-lezen, stabiel, met een key
                      die je zelf aanmaakt in Garmin Connect.
  LoginReader         Via de Garmin-login van python-garminconnect (onofficieel).
  CsvReader           Uit de CSV-export van Garmin Connect. Werkt altijd.

Uploaden
  GarminUploader      python-garminconnect `import_activity` (onofficieel). Imports worden
                      niet doorgestuurd naar Strava.
  ExportUploader      Zet het bestand klaar in ~/.mywhoosh-sync/to_upload om zelf te importeren.

Na een upload kijkt de lezer of de rit echt in Garmin staat en met welke trainingsbelasting.
"""
import csv
import json
import os
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import paths

CSV_PATH = paths.HOME / "garmin_activities.csv"
ENV_FILE = paths.HOME / ".env.local"
PERSONAL_TOKEN = paths.HOME / "personal_token.json"
PERSONAL_BASE = "https://personal.connectapi.garmin.com"
PERSONAL_TOKEN_URL = (PERSONAL_BASE + "/personalapitoken-service/personal-api/"
                      "personal-api-key/token")
KEY_NAME = "GARMIN_PERSONAL_API_KEY"


# ---------- gemeenschappelijk ----------
def _parse_gmt(s):
    return datetime.strptime(s[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)


def activity_from_json(a):
    """Garmin-activiteit (activitylist-formaat) naar ons formaat."""
    return {
        "id": str(a.get("activityId")),
        "name": a.get("activityName") or "",
        "type": (a.get("activityType") or {}).get("typeKey", ""),
        "start": _parse_gmt(a["startTimeGMT"]),
        "duration_s": a.get("elapsedDuration") or a.get("duration"),
        "distance_m": a.get("distance"),
        "avg_power": a.get("avgPower"),
        "avg_hr": a.get("averageHR"),
        "training_load": a.get("activityTrainingLoad"),
        "aerobic_te": a.get("aerobicTrainingEffect"),
        "anaerobic_te": a.get("anaerobicTrainingEffect"),
        "hr_zones_s": [a.get(f"hrTimeInZone_{i}") for i in range(1, 6)]
        if any(a.get(f"hrTimeInZone_{i}") for i in range(1, 6)) else None,
        "manufacturer": a.get("manufacturer"),
        # extra kerncijfers voor de detailweergave (allemaal optioneel: niet elk toestel meet alles)
        "moving_s": a.get("movingDuration"),
        "avg_speed": a.get("averageSpeed"),          # m/s
        "max_speed": a.get("maxSpeed"),
        "elev_gain": a.get("elevationGain"),
        "max_hr": a.get("maxHR"),
        "cadence": a.get("averageRunningCadenceInStepsPerMinute") or a.get("averageBikingCadenceInRevPerMinute"),
        "calories": a.get("calories"),
        "stride_m": round(a["avgStrideLength"] / 100, 2) if a.get("avgStrideLength") else None,
        # beste gemiddelde vermogen per duur (s), zoals Garmin het per rit bewaart; voor de drempel (CP)
        "power_best": None if a.get("excludeFromPowerCurveReports") else
        ({int(k.split("_")[1]): v for k, v in a.items() if k.startswith("maxAvgPower_") and k.split("_")[1].isdigit() and v}
         or None),
    }


def _write_private(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


# ---------- Personal API key ----------
def read_personal_key():
    if os.environ.get(KEY_NAME):
        return os.environ[KEY_NAME].strip()
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            k, _, v = line.partition("=")
            if k.strip() == KEY_NAME and v.strip():
                return v.strip().strip('"').strip("'")
    return None


def save_personal_key(key: str):
    key = key.strip()
    lines = []
    if ENV_FILE.exists():
        lines = [ln for ln in ENV_FILE.read_text(encoding="utf-8").splitlines()
                 if ln.partition("=")[0].strip() != KEY_NAME]
    lines.append(f"{KEY_NAME}={key}")
    _write_private(ENV_FILE, "\n".join(lines) + "\n")
    PERSONAL_TOKEN.unlink(missing_ok=True)


def weather_from_json(w):
    """Garmin-weer bij een activiteit. Temperatuur komt in Fahrenheit."""
    if not isinstance(w, dict) or not w:
        return None
    desc = ((w.get("weatherTypeDTO") or {}).get("desc") or "").strip()
    f = w.get("temp")
    temp = round((f - 32) * 5 / 9, 1) if isinstance(f, (int, float)) else None
    wind = w.get("windSpeed")
    wet = any(x in desc.lower() for x in ("rain", "drizzle", "shower", "snow", "sleet", "thunder", "storm", "regen"))
    return {"wet": wet, "temp_c": temp, "desc": desc or None, "humidity": w.get("relativeHumidity"),
            "wind_kmh": round(wind * 1.609) if isinstance(wind, (int, float)) else None}


def split_from_json(x):
    return {"distance_m": x.get("distance"), "duration_s": x.get("duration"), "moving_s": x.get("movingDuration"),
            "avg_speed": x.get("averageSpeed"), "avg_hr": x.get("averageHR"), "max_hr": x.get("maxHR"),
            "elev_gain": x.get("elevationGain"), "elev_loss": x.get("elevationLoss"),
            "cadence": x.get("averageRunCadence") or x.get("averageBikeCadence"), "avg_power": x.get("averagePower")}


DETAIL_KEYS = {"t": ("sumElapsedDuration", "sumDuration"), "dist": ("sumDistance",), "hr": ("directHeartRate",),
               "speed": ("directSpeed", "directGradeAdjustedSpeed"), "alt": ("directElevation",),
               "cad": ("directDoubleCadence", "directRunCadence", "directBikeCadence"), "power": ("directPower",)}


def details_from_json(data, points=300):
    """Tijdreeks van een activiteit (Garmin 'details'), teruggebracht tot hooguit `points` gemiddelden.
    Elke reeks is een lijst even lang als `t`; ontbrekende metingen zijn None. Lege reeksen vallen weg."""
    desc = {d.get("key"): d.get("metricsIndex") for d in (data or {}).get("metricDescriptors") or []}
    rows = [x.get("metrics") or [] for x in (data or {}).get("activityDetailMetrics") or []]
    if not rows:
        return None
    cols = {}
    for k, names in DETAIL_KEYS.items():
        i = next((desc[n] for n in names if n in desc), None)
        if i is not None:
            cols[k] = [r[i] if i < len(r) and isinstance(r[i], (int, float)) else None for r in rows]
    if "t" not in cols:
        return None
    n = len(rows)
    size = max(1, -(-n // points))
    out = {}
    for k, vals in cols.items():
        agg = []
        for a in range(0, n, size):
            chunk = [v for v in vals[a:a + size] if v is not None]
            if k in ("t", "dist"):
                agg.append(chunk[-1] if chunk else None)
            else:
                agg.append(round(sum(chunk) / len(chunk), 3) if chunk else None)
        if any(v is not None for v in agg):
            out[k] = agg
    return out


class GearApi:
    """Fietsen in Garmin, welke activiteiten aan welke fiets hangen, en het weer per activiteit."""

    def _raw(self, path, params=None):
        raise NotImplementedError

    def _gear(self, want, fallback):
        data = self._raw("/gear-service/gear/v2/list", {"start": 0, "limit": 50}) or []
        items = data if isinstance(data, list) else (data.get("gearList") or data.get("items") or data.get("gear") or [])
        out = []
        for g in items:
            kind = str(g.get("gearTypeName") or g.get("gearType") or g.get("gearTypeKey") or "").lower()
            if kind and want not in kind:
                continue
            if not kind and want != "bike":
                continue
            out.append({"uuid": g.get("uuid") or g.get("gearUuid"), "status": g.get("gearStatusName") or g.get("status"),
                        "name": g.get("displayName") or g.get("customMakeModel") or g.get("gearModelName") or fallback,
                        "max_km": round(g["maximumMeters"] / 1000) if g.get("maximumMeters") else None})
        return [g for g in out if g["uuid"]]

    def bike_gear(self):
        return self._gear("bike", "Fiets")

    def shoe_gear(self):
        return self._gear("shoe", "Schoen")

    def gear_activity_ids(self, uuid):
        last = None
        for u in dict.fromkeys([uuid, uuid.replace("-", "")]):
            try:
                acts = self._raw(f"/activitylist-service/activities/{u}/gear", {"start": 0, "limit": 1000}) or []
                return [str(a.get("activityId")) for a in acts if a.get("activityId")]
            except Exception as e:
                last = e
        raise last

    def activity_splits(self, activity_id):
        """Rondes van de activiteit zoals het toestel ze opnam (bij lopen standaard per km)."""
        data = self._raw(f"/activity-service/activity/{activity_id}/splits") or {}
        return [split_from_json(x) for x in (data.get("lapDTOs") or [])]

    def activity_details(self, activity_id):
        """Verloop van de activiteit (hartslag, snelheid, hoogte, cadans) als korte tijdreeks."""
        return details_from_json(self._raw(f"/activity-service/activity/{activity_id}/details",
                                           {"maxChartSize": 2000, "maxPolylineSize": 0}))

    def activity_weather(self, activity_id):
        return weather_from_json(self._raw(f"/activity-service/activity/{activity_id}/weather"))


class PersonalApiError(Exception):
    pass


class PersonalApiReader(GearApi):
    """Officiële, alleen-lezen Garmin Personal API."""
    name = "personal_api"
    label = "Garmin Personal API"
    official = True

    def __init__(self, key=None, opener=urllib.request.urlopen):
        self.key = key or read_personal_key()
        self._open = opener
        self.error = None

    def connected(self):
        return bool(self.key)

    # Het access token is 24 u geldig en niet te vernieuwen: na 20 u een nieuw vragen.
    def _token(self):
        if PERSONAL_TOKEN.exists():
            try:
                d = json.loads(PERSONAL_TOKEN.read_text())
                if time.time() - d["ts"] < 20 * 3600:
                    return d["token"]
            except Exception:
                pass
        req = urllib.request.Request(PERSONAL_TOKEN_URL, method="POST", data=b"",
                                     headers={"Authorization": f"ApiKey {self.key}"})
        try:
            with self._open(req, timeout=30) as r:
                token = r.read().decode().strip().strip('"')
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise PersonalApiError("Garmin weigert de Personal API-key. Hij is fout, "
                                       "verwijderd of verlopen. Maak een nieuwe aan.") from e
            raise PersonalApiError(f"Token aanvragen mislukt ({e.code}).") from e
        if not token:
            raise PersonalApiError("Garmin gaf een leeg token terug.")
        _write_private(PERSONAL_TOKEN, json.dumps({"token": token, "ts": time.time()}))
        return token

    def _get(self, path, params, retry=True):
        url = PERSONAL_BASE + path + "?" + urllib.parse.urlencode(params)
        for attempt in range(4):
            req = urllib.request.Request(url, headers={
                "Authorization": f"Bearer {self._token()}", "Accept": "application/json"})
            try:
                with self._open(req, timeout=30) as r:
                    return json.loads(r.read() or b"null")
            except urllib.error.HTTPError as e:
                if e.code == 401 and retry:
                    PERSONAL_TOKEN.unlink(missing_ok=True)
                    retry = False
                    continue
                if e.code in (429, 502, 503):
                    time.sleep(2 * (attempt + 1))
                    continue
                raise PersonalApiError(f"Garmin Personal API gaf fout {e.code}.") from e
        raise PersonalApiError("Garmin Personal API bleef te druk (429/5xx).")

    def _raw(self, path, params=None):
        return self._get(path, params or {})

    def list_activities(self, d_from, d_to):
        """Nieuwste eerst, per 20 (groter geeft fout 500), tot vóór het bereik."""
        out, start, limit = [], 0, 20
        lower = datetime.combine(d_from - timedelta(days=1), datetime.min.time(), timezone.utc)
        upper = datetime.combine(d_to + timedelta(days=2), datetime.min.time(), timezone.utc)
        while True:
            batch = self._get("/activitylist-service/activities/search/activities",
                              {"start": start, "limit": limit}) or []
            for a in batch:
                if not a.get("startTimeGMT"):
                    continue
                act = activity_from_json(a)
                if lower <= act["start"] <= upper:
                    out.append(act)
            if len(batch) < limit:
                break
            last = [a for a in batch if a.get("startTimeGMT")]
            if last and _parse_gmt(last[-1]["startTimeGMT"]) < lower:
                break
            start += limit
            time.sleep(0.3)
        return out


    # --- lichaam: herstel en zones ---
    def health(self, d_from, d_to):
        """Per dag: HRV, rusthartslag, slaap, Body Battery. Ontbrekende dagen zijn normaal."""
        days = {}
        day = lambda d: days.setdefault(d, {"date": d})
        a, b = d_from.isoformat(), d_to.isoformat()
        try:
            hrv = self._get(f"/hrv-service/hrv/daily/{a}/{b}", {}) or {}
            for h in hrv.get("hrvSummaries", []) or []:
                d = h.get("calendarDate")
                if d:
                    base = h.get("baseline") or {}
                    day(d).update(hrv=h.get("lastNightAvg"), hrv_week=h.get("weeklyAvg"),
                                  hrv_status=h.get("status"),
                                  hrv_low=base.get("balancedLow"), hrv_high=base.get("balancedUpper"))
        except PersonalApiError:
            pass
        start = d_from
        while start <= d_to:  # dagoverzichten per 60 dagen (grotere antwoorden geven 500)
            end = min(start + timedelta(days=59), d_to)
            try:
                ds = self._get("/usersummary-service/v2/dailysummaries",
                               {"startDate": start.isoformat(), "endDate": end.isoformat()}) or {}
                for x in ds.get("data", []) or []:
                    d = x.get("calendarDate") or x.get("date")
                    if d:
                        day(d).update(rhr=(x.get("heartRate") or {}).get("restingValue"),
                                      bb_max=(x.get("bodyBattery") or {}).get("maxValue"),
                                      bb_min=(x.get("bodyBattery") or {}).get("minValue"),
                                      stress=(x.get("stress") or {}).get("avgLevel"))
            except PersonalApiError:
                pass
            start = end + timedelta(days=1)
        start = d_from
        while start <= d_to:  # slaap per 31 dagen
            end = min(start + timedelta(days=30), d_to)
            try:
                sl = self._get("/sleep-service/sleep/dailySleepSummariesByDate",
                               {"startDate": start.isoformat(), "endDate": end.isoformat()}) or []
                for x in (sl if isinstance(sl, list) else sl.get("data", [])):
                    d = x.get("calendarDate")
                    if d:
                        day(d).update(sleep_s=x.get("sleepTimeSeconds"),
                                      sleep_score=((x.get("sleepScores") or {}).get("overall") or {}).get("value"))
            except PersonalApiError:
                pass
            start = end + timedelta(days=1)
        return [days[k] for k in sorted(days)]

    def hr_zones(self):
        """Ondergrenzen van hartslagzones 1-5 (fietsen als het bestaat)."""
        try:
            z = self._get("/biometric-service/heartRateZones/v2", {}) or []
        except PersonalApiError:
            return None
        items = z if isinstance(z, list) else [z]
        pick = next((i for i in items if "CYCL" in str(i.get("sport", "")).upper()), None) or \
            next((i for i in items if str(i.get("sport", "")).upper() in ("DEFAULT", "GENERIC")), None) or \
            (items[0] if items else None)
        if not pick:
            return None
        lows = [pick.get(f"zone{i}Floor") for i in range(1, 6)]
        return {"floors": lows, "max": pick.get("maxHeartRateUsed")} if all(lows) else None


# ---------- Garmin-login (python-garminconnect) ----------
class GarminUploader:
    """Onofficiële login via python-garminconnect. Uploadt als import."""
    name = "garmin"
    label = "Garmin-login"
    can_upload = True

    def __init__(self):
        self.api = None
        self._mfa = None
        self.error = None
        self._tried = False

    def _client(self, email=None, password=None, return_on_mfa=False):
        from garminconnect import Garmin
        return Garmin(email, password, return_on_mfa=return_on_mfa)

    def connected(self):
        """Hervat met bewaarde tokens (één keer per proces)."""
        if self.api:
            return True
        if self._tried:
            return False
        self._tried = True
        if (paths.TOKENS / "garmin_tokens.json").exists():
            try:
                g = self._client()
                g.login(str(paths.TOKENS))
                self.api = g
                return True
            except Exception as e:
                self.error = str(e)[:300]
        # Zonder bruikbaar token: opnieuw inloggen met GARMIN_EMAIL/GARMIN_PASSWORD uit .env.
        email, pw = os.environ.get("GARMIN_EMAIL"), os.environ.get("GARMIN_PASSWORD")
        if email and pw:
            try:
                if self.login(email, pw) == "needs_mfa":
                    self.error = ("Garmin vraagt een MFA-code. Log één keer in via de app; "
                                  "daarna werkt het token zonder code.")
                    self._mfa = None
                    return False
                return True
            except Exception as e:
                self.error = str(e)[:300]
        return False

    def login(self, email, password):
        g = self._client(email, password, return_on_mfa=True)
        status, state = g.login(str(paths.TOKENS))
        if status == "needs_mfa":
            self._mfa = (g, state)
            return "needs_mfa"
        return self._finish(g)

    def mfa(self, code):
        if not self._mfa:
            raise RuntimeError("Geen MFA-login bezig. Start opnieuw.")
        g, state = self._mfa
        g.resume_login(state, code)
        self._mfa = None
        return self._finish(g)

    def _finish(self, g):
        paths.TOKENS.mkdir(parents=True, exist_ok=True)
        g.client.dump(str(paths.TOKENS))
        try:
            os.chmod(paths.TOKENS / "garmin_tokens.json", 0o600)
        except OSError:
            pass
        self.api, self.error, self._tried = g, None, True
        return "ok"

    def list_activities(self, d_from, d_to):
        raw = self.api.get_activities_by_date((d_from - timedelta(days=1)).isoformat(),
                                              (d_to + timedelta(days=1)).isoformat())
        return [activity_from_json(a) for a in raw if a.get("startTimeGMT")]

    def upload(self, path: Path):
        from garminconnect import GarminConnectConnectionError
        try:
            res = self.api.import_activity(str(path))
        except GarminConnectConnectionError as e:
            if "duplicate" in str(e).lower() or "409" in str(e):
                return "duplicate", None, "Garmin: activiteit bestaat al"
            return "failed", None, str(e)[:500]
        except Exception as e:
            return "failed", None, str(e)[:500]
        r = res.get("detailedImportResult", res) if isinstance(res, dict) else {}
        if r.get("successes"):
            return "uploaded", str(r["successes"][0].get("internalId") or ""), None
        if "duplicate" in json.dumps(r.get("failures", "")).lower():
            return "duplicate", None, "Garmin: duplicaat"
        if isinstance(res, dict) and res.get("status") == "uploaded":
            return "uploaded", None, None
        return "failed", None, json.dumps(res)[:500]


class LoginReader(GearApi):
    """Lezen via de Garmin-login, als er geen Personal API-key is."""
    name = "garmin_login"
    label = "Garmin-login"
    official = False

    def __init__(self, uploader: GarminUploader):
        self.up = uploader
        self.error = None

    def connected(self):
        return self.up.connected()

    def list_activities(self, d_from, d_to):
        return self.up.list_activities(d_from, d_to)

    def _raw(self, path, params=None):
        if not self.up.connected():
            raise RuntimeError("Garmin niet gekoppeld.")
        return self.up.api.connectapi(path, params=params)


# ---------- CSV / handmatig ----------
def _parse_duration(v):
    if not v:
        return None
    try:
        parts = [float(p) for p in v.strip().split(":")]
    except ValueError:
        return None
    s = 0.0
    for p in parts:
        s = s * 60 + p
    return s


def _parse_number(v):
    if not v:
        return None
    try:
        return float(v.strip().replace(",", ""))
    except ValueError:
        return None


class CsvReader:
    name = "csv"
    label = "Garmin CSV-export"
    official = True

    def __init__(self, csv_path: Path = CSV_PATH):
        self.csv_path = csv_path
        self.error = None

    def connected(self):
        return self.csv_path.exists()

    def list_activities(self, d_from, d_to):
        if not self.csv_path.exists():
            return []
        out = []
        with open(self.csv_path, newline="", encoding="utf-8-sig") as f:
            for i, row in enumerate(csv.DictReader(f)):
                low = {k.strip().lower(): v for k, v in row.items() if k}
                raw = low.get("date") or low.get("datum") or ""
                try:
                    start_local = datetime.strptime(raw.strip()[:19], "%Y-%m-%d %H:%M:%S")
                except ValueError:
                    continue
                start = start_local.astimezone().astimezone(timezone.utc)  # CSV = lokale tijd
                if not (d_from - timedelta(days=1) <= start.date() <= d_to + timedelta(days=1)):
                    continue
                dist_km = _parse_number(low.get("distance") or low.get("afstand"))
                out.append({
                    "id": f"csv-{i}",
                    "name": low.get("title") or low.get("titel") or "",
                    "type": low.get("activity type") or low.get("activiteittype") or "",
                    "start": start,
                    "duration_s": _parse_duration(low.get("elapsed time") or low.get("time")
                                                  or low.get("tijd")),
                    "distance_m": dist_km * 1000 if dist_km is not None else None,
                    "avg_power": _parse_number(low.get("avg power")),
                    "avg_hr": _parse_number(low.get("avg hr")),
                    "training_load": _parse_number(low.get("training load")),
                })
        return out


class ExportUploader:
    name = "export"
    label = "Klaarzetten voor import"
    can_upload = False

    def connected(self):
        return True

    def upload(self, path: Path):
        paths.TO_UPLOAD.mkdir(parents=True, exist_ok=True)
        dest = paths.TO_UPLOAD / path.name
        shutil.copy2(path, dest)
        return "exported", None, f"Klaargezet in {dest}"


# ---------- samengesteld ----------
class Backend:
    """Eén lezer + één uploader. De rest van de tool praat alleen hiermee."""

    def __init__(self, reader, uploader):
        self.reader, self.uploader = reader, uploader

    @property
    def name(self):
        return self.reader.name if self.reader else "none"

    @property
    def can_upload(self):
        return self.uploader.can_upload and self.uploader.connected()

    def connected(self):
        return bool(self.reader) and self.reader.connected()

    def list_activities(self, d_from, d_to):
        return self.reader.list_activities(d_from, d_to)

    def upload(self, path):
        up = self.uploader if self.can_upload else ExportUploader()
        return up.upload(path)

    def status(self):
        return {
            "read": {"source": self.reader.name if self.reader else None,
                     "label": self.reader.label if self.reader else None,
                     "official": getattr(self.reader, "official", False),
                     "connected": self.connected()},
            "upload": {"target": "garmin" if self.can_upload else "export",
                       "label": "Garmin-login" if self.can_upload else "Klaarzetten voor import",
                       "error": getattr(self.uploader, "error", None)},
            "has_personal_key": bool(read_personal_key()),
            "has_csv": CSV_PATH.exists(),
        }


def make_backend(prefer="auto", uploader=None):
    """Lezer: Personal API > Garmin-login > CSV. Uploader: Garmin-login > klaarzetten."""
    up = uploader or GarminUploader()
    if prefer == "csv":
        reader = CsvReader()
    elif read_personal_key() and prefer in ("auto", "personal"):
        reader = PersonalApiReader()
    elif up.connected():
        reader = LoginReader(up)
    else:
        reader = CsvReader() if CSV_PATH.exists() else None
    return Backend(reader, up)
