"""Fietsen en onderdelen: wat erop zit, sinds wanneer, hoeveel km, en wanneer vervangen.

Kilometers komen uit je ritten: fietsactiviteiten in Garmin plus lokale MyWhoosh-ritten die
(nog) niet in Garmin staan. Een rit binnen telt voor de fiets die je binnen gebruikt, een rit
buiten voor de fiets die je buiten gebruikt. Per onderdeel kies je of het buiten, binnen of
allebei meetelt: banden slijten niet op een trainer, de cassette van de trainer wel.

Alles staat in ~/.mywhoosh-sync/gear.json en bikes/<id>.png, nooit in de repo.
"""
import json
import logging
import shutil
import struct
import uuid
from datetime import date, datetime, timedelta, timezone

from . import paths, plan

log = logging.getLogger("m2g")
FILE = paths.HOME / "gear.json"
PHOTOS = paths.HOME / "bikes"
LEGACY = paths.HOME / "bike.json"

COUNTS = ("outdoor", "indoor", "all")
# type, label, ankerpunt in mm (trapas = oorsprong, y omhoog), telt mee, km-grens, maanden-grens
PART_TYPES = [
    ("frame", "Frame", [190, 470], "all", None, None),
    ("cockpit", "Stuur en extensions", [640, 600], "all", None, None),
    ("armpads", "Armkussens of stuurlint", [515, 612], "all", None, 24),
    ("saddle", "Zadel", [-120, 712], "all", None, None),
    ("wheel_front", "Voorwiel", [440, 160], "outdoor", None, None),
    ("wheel_rear", "Achterwiel", [-549, 250], "outdoor", None, None),
    ("tire_front", "Voorband", [358, 298], "outdoor", 4000, 36),
    ("tire_rear", "Achterband", [-660, 260], "outdoor", 3000, 36),
    ("brake_pads", "Remblokken", [520, 330], "outdoor", 3000, None),
    ("crankset", "Crankstel en vermogensmeter", [0, 0], "all", None, None),
    ("chainrings", "Kettingbladen", [-70, 80], "all", 20000, None),
    ("pedals", "Pedalen", [152, -112], "all", 30000, None),
    ("cleats", "Schoenplaatjes", [180, -130], "all", 8000, 18),
    ("chain", "Ketting", [-200, 113], "all", 4000, None),
    ("cassette", "Cassette", [-399, 70], "outdoor", 12000, None),
    ("shifting", "Schakelgroep", [-388, -20], "all", None, None),
    ("trainer_cassette", "Cassette van de trainer", [-480, 160], "indoor", 15000, None),
    ("trainer", "Rollen of trainer", [-399, -266], "indoor", None, None),
]
TYPES = {t[0]: dict(zip(("id", "label", "at", "counts", "limit_km", "limit_months"), t)) for t in PART_TYPES}


def _id():
    return uuid.uuid4().hex[:8]


def _d(v):
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


# ---------- opslag ----------
def load():
    try:
        cfg = json.loads(FILE.read_text())
    except (OSError, ValueError):
        cfg = {"bikes": []}
        if LEGACY.exists():          # setup uit de eerste versie overnemen
            try:
                old = json.loads(LEGACY.read_text()).get("setup") or {}
            except ValueError:
                old = {}
            rename = {"tires": "tire_rear", "wheel_front": "wheel_front", "wheel_rear": "wheel_rear"}
            if old:
                comps = [new_component(rename.get(k, k), v) for k, v in old.items() if rename.get(k, k) in TYPES]
                cfg["bikes"].append(new_bike("Mijn fiets", comps))
    cfg.setdefault("bikes", [])
    return cfg


def new_bike(name="Nieuwe fiets", components=None, indoor=True, outdoor=True):
    return {"id": _id(), "name": name, "indoor": indoor, "outdoor": outdoor, "components": components or []}


def new_component(part, name="", installed=None, **kw):
    t = TYPES[part]
    return {"id": _id(), "part": part, "name": name, "installed": (installed or date.today()).isoformat(),
            "retired": None, "counts": kw.get("counts", t["counts"]), "limit_km": kw.get("limit_km", t["limit_km"]),
            "limit_months": kw.get("limit_months", t["limit_months"]), "start_km": kw.get("start_km", 0)}


def _clean(cfg):
    """Alleen gekende velden, geldige waarden. Beschermt tegen rommel uit de UI."""
    bikes = []
    for b in (cfg.get("bikes") or [])[:12]:
        comps = []
        for c in (b.get("components") or [])[:80]:
            if c.get("part") not in TYPES:
                continue
            num = lambda v: (max(0, int(float(v))) if v not in (None, "") else None)
            comps.append({"id": str(c.get("id") or _id())[:16], "part": c["part"], "name": str(c.get("name") or "").strip()[:120],
                          "installed": (_d(c.get("installed")) or date.today()).isoformat(),
                          "retired": _d(c.get("retired")).isoformat() if _d(c.get("retired")) else None,
                          "counts": c.get("counts") if c.get("counts") in COUNTS else TYPES[c["part"]]["counts"],
                          "limit_km": num(c.get("limit_km")), "limit_months": num(c.get("limit_months")),
                          "start_km": num(c.get("start_km")) or 0})
        nb = {"id": str(b.get("id") or _id())[:16], "name": str(b.get("name") or "Fiets").strip()[:60],
              "indoor": bool(b.get("indoor")), "outdoor": bool(b.get("outdoor")), "components": comps}
        if isinstance(b.get("photo"), dict):
            nb["photo"] = b["photo"]
        bikes.append(nb)
    return {"bikes": bikes}


def save(cfg):
    old = {b["id"]: b for b in load()["bikes"]}
    cfg = _clean(cfg)
    for b in cfg["bikes"]:                     # foto-gegevens komen nooit uit de UI
        b.pop("photo", None)
        if old.get(b["id"], {}).get("photo"):
            b["photo"] = old[b["id"]]["photo"]
    paths.ensure_dirs()
    FILE.write_text(json.dumps(cfg, indent=2, ensure_ascii=False))
    for gone in set(old) - {b["id"] for b in cfg["bikes"]}:
        (PHOTOS / f"{gone}.png").unlink(missing_ok=True)
    return cfg


def replace(cfg, bike_id, comp_id, when=None):
    """Onderdeel vervangen: het oude krijgt een einddatum, een nieuw gelijkaardig begint vandaag."""
    when = when or date.today()
    for b in cfg["bikes"]:
        for c in b["components"]:
            if c["id"] == comp_id and b["id"] == bike_id and not c["retired"]:
                c["retired"] = when.isoformat()
                n = new_component(c["part"], c["name"], when, counts=c["counts"], limit_km=c["limit_km"],
                                  limit_months=c["limit_months"])
                b["components"].append(n)
                return save(cfg), n["id"]
    raise KeyError("Onderdeel niet gevonden.")


# ---------- foto per fiets ----------
def _png_size(p):
    with open(p, "rb") as f:
        head = f.read(24)
    if head[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Geen PNG-bestand.")
    return struct.unpack(">II", head[16:24])


def photo_path(bike_id):
    return PHOTOS / f"{bike_id}.png"


def set_photo(bike_id, src, rear, front, anchors=None):
    cfg = load()
    b = next((x for x in cfg["bikes"] if x["id"] == bike_id or x["name"].lower() == str(bike_id).lower()), None)
    if not b:
        raise KeyError("Fiets niet gevonden.")
    w, h = _png_size(src)
    PHOTOS.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, photo_path(b["id"]))
    b["photo"] = {"width": w, "height": h, "rear_axle": list(rear), "front_axle": list(front), "anchors": anchors or {}}
    FILE.write_text(json.dumps(cfg, indent=2, ensure_ascii=False))
    return b


def remove_photo(bike_id):
    cfg = load()
    for b in cfg["bikes"]:
        if b["id"] == bike_id or b["name"].lower() == str(bike_id).lower():
            b.pop("photo", None)
            photo_path(b["id"]).unlink(missing_ok=True)
    FILE.write_text(json.dumps(cfg, indent=2, ensure_ascii=False))


# ---------- ritten en kilometers ----------
CYCLING = ("cycling", "biking", "ride", "bike")


def is_indoor_type(t):
    t = (t or "").lower()
    return "indoor" in t or "virtual" in t or "trainer" in t


def rides(backend, d_from, d_to):
    """Fietsritten in het bereik, elk één keer: Garmin plus lokale ritten die niet in Garmin staan."""
    out, acts = [], []
    if backend is not None and backend.connected():
        try:
            acts = [a for a in backend.list_activities(d_from, d_to) if any(k in (a.get("type") or "").lower() for k in CYCLING)]
        except Exception as e:
            log.warning("Garmin-activiteiten voor slijtage: %s", e)
    for a in acts:
        out.append({"start": a["start"], "km": (a.get("distance_m") or 0) / 1000, "indoor": is_indoor_type(a.get("type")), "src": "garmin"})
    lo = datetime.combine(d_from, datetime.min.time(), timezone.utc)
    local = [r for r in plan.scan().values() if r["start"] >= lo and r.get("distance_m")]
    matched = plan.match(local, acts) if acts else {}
    for r in local:
        if r["key"] in matched or r.get("manufacturer") == "garmin":
            continue
        indoor = bool(r.get("virtual")) or r["source"] in ("mywhoosh", "cloud")
        out.append({"start": r["start"], "km": r["distance_m"] / 1000, "indoor": indoor, "src": r["source"]})
    return out


def _add_months(d, m):
    y, mo = divmod(d.month - 1 + m, 12)
    return date(d.year + y, mo + 1, min(d.day, 28))


def compute(cfg, ride_list, today=None):
    """Per onderdeel: km (binnen/buiten), leeftijd, slijtage en geschatte vervangdatum."""
    today = today or date.today()
    indoor_bike = next((b["id"] for b in cfg["bikes"] if b["indoor"]), None)
    outdoor_bike = next((b["id"] for b in cfg["bikes"] if b["outdoor"]), None)
    for r in ride_list:
        r["bike"] = indoor_bike if r["indoor"] else outdoor_bike
        r["day"] = r["start"].astimezone().date()
    stats = {}
    for b in cfg["bikes"]:
        bike_rides = [r for r in ride_list if r["bike"] == b["id"]]
        for c in b["components"]:
            start, end = _d(c["installed"]), _d(c["retired"]) or today
            ok = lambda r: start <= r["day"] <= end and (c["counts"] == "all" or (c["counts"] == "indoor") == r["indoor"])
            mine = [r for r in bike_rides if ok(r)]
            km_in = sum(r["km"] for r in mine if r["indoor"])
            km_out = sum(r["km"] for r in mine if not r["indoor"])
            km = (c.get("start_km") or 0) + km_in + km_out
            recent = sum(r["km"] for r in mine if r["day"] > today - timedelta(days=56))
            per_day = recent / 56
            eta, eta_by = None, None
            pct = km / c["limit_km"] if c.get("limit_km") else None
            if c.get("limit_km") and not c["retired"]:
                left = c["limit_km"] - km
                if left <= 0:
                    eta = today
                elif per_day > 0:
                    eta = today + timedelta(days=round(left / per_day))
                eta_by = "km" if eta else None
            if c.get("limit_months") and not c["retired"]:
                by_age = _add_months(start, c["limit_months"])
                if eta is None or by_age < eta:
                    eta, eta_by = by_age, "leeftijd"
                age_pct = (today - start).days / max(1, (by_age - start).days)
                pct = max(pct or 0, age_pct)
            status = "retired" if c["retired"] else "ok"
            if not c["retired"] and (pct or eta):
                if (pct and pct >= 1) or (eta and eta <= today):
                    status = "due"
                elif (pct and pct >= .8) or (eta and eta <= today + timedelta(days=30)):
                    status = "soon"
            stats[c["id"]] = {"km": round(km), "km_indoor": round(km_in), "km_outdoor": round(km_out),
                              "rides": len(mine), "age_days": (end - start).days, "per_week": round(per_day * 7),
                              "pct": round(pct, 3) if pct is not None else None,
                              "eta": eta.isoformat() if eta else None, "eta_by": eta_by, "status": status,
                              "last_ride": max((r["day"] for r in mine), default=None)}
    return stats


def summary(backend, today=None):
    cfg = load()
    today = today or date.today()
    starts = [_d(c["installed"]) for b in cfg["bikes"] for c in b["components"]]
    d_from = max(min(starts, default=today), today - timedelta(days=3 * 365))
    rl = rides(backend, d_from, today) if starts else []
    for b in cfg["bikes"]:
        b["photo_v"] = int(photo_path(b["id"]).stat().st_mtime) if b.get("photo") and photo_path(b["id"]).exists() else 0
    return {"bikes": cfg["bikes"], "stats": compute(cfg, rl, today), "types": list(TYPES.values()),
            "counted_rides": len(rl), "since": d_from.isoformat(),
            "garmin": bool(backend is not None and backend.connected())}
