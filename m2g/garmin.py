"""Garmin-backends.

GarthBackend   Logt in via garth en uploadt rechtstreeks. Garmin wijzigde zijn login in
               maart 2026 en garth wordt niet meer onderhouden: inloggen kan falen
               (429). Bewaarde tokens blijven meestal wel bruikbaar.
CsvBackend     Werkt altijd. Vergelijkt met de CSV-export van Garmin Connect
               (Activiteiten > Exporteer CSV) en zet nieuwe ritten klaar in
               ~/.mywhoosh-sync/to_upload om zelf te importeren.
"""
import csv
import shutil
import warnings
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import paths

warnings.filterwarnings("ignore", category=DeprecationWarning, module="garth")

CSV_PATH = paths.HOME / "garmin_activities.csv"


class GarthBackend:
    name = "garmin"
    can_upload = True

    def __init__(self):
        import garth
        self.garth = garth
        self._mfa_state = None
        self._ok = False
        try:
            garth.resume(str(paths.TOKENS))
            _ = garth.client.username
            self._ok = True
        except Exception:
            self._ok = False

    def connected(self):
        return self._ok

    def login(self, email, password):
        res = self.garth.login(email, password, return_on_mfa=True)
        if isinstance(res, tuple) and res and res[0] == "needs_mfa":
            self._mfa_state = res[1]
            return "needs_mfa"
        return self._finish(res)

    def mfa(self, code):
        if not self._mfa_state:
            raise RuntimeError("Geen MFA-login bezig.")
        from garth import sso
        res = sso.resume_login(self._mfa_state, code)
        self._mfa_state = None
        return self._finish(res)

    def _finish(self, tokens):
        oauth1, oauth2 = tokens
        self.garth.client.configure(oauth1_token=oauth1, oauth2_token=oauth2)
        paths.TOKENS.mkdir(parents=True, exist_ok=True)
        self.garth.save(str(paths.TOKENS))
        self._ok = True
        return "ok"

    def list_activities(self, d_from, d_to):
        out, start = [], 0
        while True:
            batch = self.garth.connectapi(
                "/activitylist-service/activities/search/activities",
                params={"startDate": (d_from - timedelta(days=1)).isoformat(),
                        "endDate": (d_to + timedelta(days=1)).isoformat(),
                        "start": start, "limit": 100})
            if not batch:
                break
            for a in batch:
                if not a.get("startTimeGMT"):
                    continue
                out.append({
                    "id": str(a.get("activityId")),
                    "name": a.get("activityName") or "",
                    "type": (a.get("activityType") or {}).get("typeKey", ""),
                    "start": datetime.strptime(a["startTimeGMT"], "%Y-%m-%d %H:%M:%S")
                                     .replace(tzinfo=timezone.utc),
                    "duration_s": a.get("elapsedDuration") or a.get("duration"),
                    "distance_m": a.get("distance"),
                    "avg_power": a.get("avgPower"),
                    "avg_hr": a.get("averageHR"),
                })
            if len(batch) < 100:
                break
            start += 100
        return out

    def upload(self, path: Path):
        from garth.exc import GarthHTTPError
        try:
            with open(path, "rb") as f:
                res = self.garth.client.upload(f)
        except GarthHTTPError as e:
            code = getattr(getattr(e.error, "response", None), "status_code", None)
            if code == 409:
                return "duplicate", None, "Garmin: activiteit bestaat al (409)"
            return "failed", None, str(e)[:500]
        r = res.get("detailedImportResult", res) if isinstance(res, dict) else {}
        if r.get("successes"):
            return "uploaded", str(r["successes"][0].get("internalId") or ""), None
        if "duplicate" in str(r.get("failures", "")).lower():
            return "duplicate", None, "Garmin: duplicaat"
        return "failed", None, str(res)[:500]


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
    v = v.strip().replace(",", "")
    try:
        return float(v)
    except ValueError:
        return None


class CsvBackend:
    """Vergelijking via Garmin's CSV-export. Upload = klaarzetten voor handmatige import."""
    name = "csv"
    can_upload = False

    def __init__(self, csv_path: Path = CSV_PATH):
        self.csv_path = csv_path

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
                })
        return out

    def upload(self, path: Path):
        paths.TO_UPLOAD.mkdir(parents=True, exist_ok=True)
        dest = paths.TO_UPLOAD / path.name
        shutil.copy2(path, dest)
        return "exported", None, f"Klaargezet in {dest}"


def make_backend(prefer="auto"):
    """Kies garth als er geldige tokens zijn, anders CSV. Override met prefer='csv'/'garmin'."""
    if prefer == "csv":
        return CsvBackend()
    try:
        g = GarthBackend()
    except Exception:
        return CsvBackend()
    if prefer == "garmin" or g.connected():
        return g
    return CsvBackend()
