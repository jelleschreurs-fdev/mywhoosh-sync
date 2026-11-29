"""FIT lezen, samenvatten en opschonen.

clean_fit() is gebaseerd op MyWhoosh2Garmin (JayQueue, GPL-3.0), dat op zijn beurt
mw2gc (embeddedc) als voorbeeld gebruikte.
"""
import gzip
from datetime import datetime, timezone
from pathlib import Path

from fit_tool.fit_file import FitFile
from fit_tool.fit_file_builder import FitFileBuilder
from fit_tool.profile.messages.device_info_message import DeviceInfoMessage
from fit_tool.profile.messages.file_id_message import FileIdMessage
from fit_tool.profile.messages.record_message import RecordMessage, RecordTemperatureField
from fit_tool.profile.messages.session_message import SessionMessage

FIT_EPOCH = 631065600  # 1989-12-31T00:00:00Z
GARMIN_MANUFACTURER = 1


def read_fit(path: Path) -> FitFile:
    data = path.read_bytes()
    if path.name.lower().endswith(".gz"):
        data = gzip.decompress(data)
    return FitFile.from_bytes(data)


def to_dt(v):
    if v is None:
        return None
    if v > 1e12:  # ms sinds unix-epoch (fit_tool)
        return datetime.fromtimestamp(v / 1000, timezone.utc)
    if v > 1e9:   # s sinds unix-epoch
        return datetime.fromtimestamp(v, timezone.utc)
    return datetime.fromtimestamp(v + FIT_EPOCH, timezone.utc)


def _enum(v):
    return getattr(v, "name", v)


def summarize(fit: FitFile) -> dict:
    """Kerngegevens van een rit. Ontbrekende sessiewaarden worden uit de records berekend."""
    s = {"start": None, "manufacturer": None, "sport": None, "sub_sport": None, "duration_s": None,
         "distance_m": None, "avg_power": None, "avg_hr": None, "max_power": None,
         "calories": None, "ascent_m": None, "np": None, "virtual": False}
    pwr, hr, first_ts, last_ts, last_dist = [], [], None, None, None
    for r in fit.records:
        m = r.message
        if isinstance(m, FileIdMessage):
            s["manufacturer"] = m.manufacturer
            s["start"] = s["start"] or to_dt(m.time_created)
        elif isinstance(m, RecordMessage):
            ts = to_dt(m.timestamp)
            if ts:
                first_ts = first_ts or ts
                last_ts = ts
            if m.power is not None:
                pwr.append(m.power)
            if m.heart_rate is not None:
                hr.append(m.heart_rate)
            if m.distance is not None:
                last_dist = m.distance
        elif isinstance(m, SessionMessage):
            s["start"] = to_dt(m.start_time) or s["start"]
            s["sport"] = _enum(m.sport)
            s["sub_sport"] = _enum(m.sub_sport)
            s["max_power"] = m.max_power or None
            s["calories"] = m.total_calories or None
            s["ascent_m"] = m.total_ascent
            s["duration_s"] = m.total_elapsed_time
            s["distance_m"] = m.total_distance
            s["avg_power"] = m.avg_power or None
            s["avg_hr"] = m.avg_heart_rate or None
    if s["start"] is None:
        s["start"] = first_ts
    if not s["duration_s"] and first_ts and last_ts:
        s["duration_s"] = (last_ts - first_ts).total_seconds()
    if not s["distance_m"]:
        s["distance_m"] = last_dist
    if not s["avg_power"] and pwr:
        s["avg_power"] = sum(pwr) / len(pwr)
    if not s["avg_hr"] and hr:
        s["avg_hr"] = sum(hr) / len(hr)
    if not s["max_power"] and pwr:
        s["max_power"] = max(pwr)
    s["np"] = normalized_power(pwr)
    # 58 = virtual_activity (MyWhoosh, Zwift); MyWhoosh heeft fabrikantcode 331
    s["virtual"] = s["sub_sport"] in (58, "VIRTUAL_ACTIVITY", "virtual_activity") or s["manufacturer"] == 331
    s["avg_power_missing"] = bool(pwr) and not any(
        isinstance(r.message, SessionMessage) and r.message.avg_power for r in fit.records)
    return s


# Garmin berekent trainingsbelasting meestal alleen voor bestanden van een Garmin-toestel.
# Met een toestel hier wordt het bestand gemarkeerd alsof dat toestel de rit opnam.
DEVICES = {
    "edge1040": 3843, "edge1050": 4440, "edge1030plus": 3570, "edge840": 4062,
    "edge830": 3122, "edge540": 4061, "edge530": 3121,
}


def _rebuild(old, cls):
    """Nieuw bericht met alle profielvelden; het origineel definieert soms niet elk veld."""
    new = cls()
    for f in old.fields:
        if f.is_valid() and f.name and hasattr(new, f.name) and f.name != "product_name":
            try:
                setattr(new, f.name, getattr(old, f.name))
            except Exception:
                pass
    return new


def normalized_power(pwr, window=30):
    """Genormaliseerd vermogen: 30 s voortschrijdend gemiddelde, tot de vierde macht, gemiddeld, vierdemachtswortel.
    Records van MyWhoosh staan per seconde."""
    if len(pwr) < window * 2:
        return None
    run, rolled = 0.0, []
    for i, p in enumerate(pwr):
        run += p
        if i >= window:
            run -= pwr[i - window]
        if i >= window - 1:
            rolled.append((run / window) ** 4)
    return round((sum(rolled) / len(rolled)) ** 0.25)


def clean_fit(fit: FitFile, out: Path, device: str | None = None) -> None:
    """Temperatuur verwijderen, ontbrekende gemiddelden invullen en optioneel het toestel zetten."""
    product = DEVICES.get(device) if device else None
    if device and product is None:
        raise ValueError(f"Onbekend toestel: {device}. Kies uit {', '.join(DEVICES)}.")
    b = FitFileBuilder()
    cad, pwr, hr = [], [], []
    avg = lambda v: sum(v) / len(v) if v else 0
    has_creator = any(isinstance(r.message, DeviceInfoMessage) and r.message.device_index in (0, None)
                      for r in fit.records)
    for r in fit.records:
        m = r.message
        if product and isinstance(m, FileIdMessage):
            m = _rebuild(m, FileIdMessage)
            m.manufacturer, m.product = GARMIN_MANUFACTURER, product
            if not has_creator:  # MyWhoosh schrijft geen toestelinfo; Garmin verwacht die van de opnemer
                b.add(m)
                di = DeviceInfoMessage()
                di.timestamp = m.time_created
                di.device_index = 0
                di.manufacturer, di.product = GARMIN_MANUFACTURER, product
                m = di
        elif product and isinstance(m, DeviceInfoMessage) and (m.device_index in (0, None)):
            m = _rebuild(m, DeviceInfoMessage)
            m.manufacturer, m.product = GARMIN_MANUFACTURER, product
        elif isinstance(m, RecordMessage):
            m.remove_field(RecordTemperatureField.ID)
            cad.append(m.cadence or 0)
            pwr.append(m.power or 0)
            hr.append(m.heart_rate or 0)
        elif isinstance(m, SessionMessage):
            fills = {"avg_cadence": avg(cad), "avg_power": avg(pwr), "avg_heart_rate": avg(hr)}
            missing = {k: round(v) for k, v in fills.items() if not getattr(m, k) and v}
            if missing:
                m = _rebuild_session(m)  # origineel heeft die velden soms niet gedefinieerd
                for k, v in missing.items():
                    setattr(m, k, v)
            cad, pwr, hr = [], [], []
        b.add(m)
    b.build().to_file(str(out))


def _rebuild_session(old: SessionMessage) -> SessionMessage:
    """Nieuw sessiebericht met alle profielvelden, waarden overgenomen van het origineel."""
    new = SessionMessage()
    for f in old.fields:
        if f.is_valid() and f.name and hasattr(new, f.name):
            try:
                setattr(new, f.name, getattr(old, f.name))
            except Exception:
                pass
    return new


def write_plain(path: Path, out: Path) -> None:
    data = path.read_bytes()
    if path.name.lower().endswith(".gz"):
        data = gzip.decompress(data)
    out.write_bytes(data)


def streams(fit: FitFile, points: int = 160) -> dict:
    """Vermogen, hartslag, cadans en hoogte per tijdsvak (gemiddelde), voor de ritgrafiek."""
    rows = []
    for r in fit.records:
        m = r.message
        if isinstance(m, RecordMessage) and m.timestamp is not None:
            alt = getattr(m, "enhanced_altitude", None)
            if alt is None:
                alt = getattr(m, "altitude", None)
            rows.append((to_dt(m.timestamp).timestamp(), m.power, m.heart_rate, m.cadence, alt))
    if not rows:
        return {"t": [], "power": [], "hr": [], "cadence": [], "alt": []}
    t0, t1 = rows[0][0], rows[-1][0]
    span = max(t1 - t0, 1)
    n = min(points, len(rows))
    buckets = [[[], [], [], []] for _ in range(n)]
    for t, p, h, c, a in rows:
        i = min(int((t - t0) / span * n), n - 1)
        for j, v in enumerate((p, h, c, a)):
            if v is not None:
                buckets[i][j].append(v)
    mean = lambda v: round(sum(v) / len(v)) if v else None
    alt = [mean(b[3]) for b in buckets]
    # zonder echte hoogteverschillen (vlakke trainer, ontbrekend veld) geen hoogteprofiel
    real = [a for a in alt if a is not None]
    if len(real) < 2 or max(real) - min(real) < 3:
        alt = []
    return {"t": [round(span * i / n) for i in range(n)],
            "power": [mean(b[0]) for b in buckets],
            "hr": [mean(b[1]) for b in buckets],
            "cadence": [mean(b[2]) for b in buckets],
            "alt": alt,
            "hr_samples": [h for _, _, h, _, _ in rows if h]}
