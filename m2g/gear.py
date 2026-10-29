"""Fietsen en onderdelen: wat erop zit, sinds wanneer, hoeveel km, en wanneer vervangen.

Kilometers komen uit je ritten: fietsactiviteiten in Garmin plus lokale MyWhoosh-ritten die
(nog) niet in Garmin staan. Een rit binnen telt voor de fiets die je binnen gebruikt, een rit
buiten voor de fiets die je buiten gebruikt. Per onderdeel kies je of het buiten, binnen of
allebei meetelt: banden slijten niet op een trainer, de cassette van de trainer wel.

Alles staat in ~/.mywhoosh-sync/gear.json en bikes/<id>.png, nooit in de repo.
"""
import json
import logging
import re
import shutil
import uuid
from datetime import date, datetime, timedelta, timezone

from . import paths, plan

log = logging.getLogger("m2g")
FILE = paths.HOME / "gear.json"
PHOTOS = paths.HOME / "bikes"          # oude versie bewaarde foto's; die worden opgeruimd
LEGACY = paths.HOME / "bike.json"

COUNTS = ("outdoor", "indoor", "all")
# Natte ritten slijten aandrijving en remmen sneller: zoveel keer telt een natte km.
# Vuistregels, geen meting; aanpasbaar in gear.json onder "wet_factors".
WET = {"chain": 2.0, "cassette": 1.5, "chainrings": 1.5, "trainer_cassette": 1.0, "brake_pads": 2.5,
       "tire_front": 1.2, "tire_rear": 1.2, "pedals": 1.2, "cleats": 1.2}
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
    for b in cfg["bikes"]:
        b.pop("photo", None)
        b["look"] = _clean_look(b.get("look"))
    cfg.setdefault("assign", {})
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
              "indoor": bool(b.get("indoor")), "outdoor": bool(b.get("outdoor")), "components": comps,
              "garmin_uuid": str(b.get("garmin_uuid") or "")[:64] or None}
        nb["look"] = _clean_look(b.get("look"))
        bikes.append(nb)
    ids = {b["id"] for b in bikes}
    assign = {str(k)[:40]: v for k, v in (cfg.get("assign") or {}).items() if v in ids}
    wet = {k: max(1.0, min(5.0, float(v))) for k, v in (cfg.get("wet_factors") or {}).items() if k in TYPES}
    return {"bikes": bikes, "assign": assign, **({"wet_factors": wet} if wet else {})}


def assign_ride(ride_keys, bike_id):
    """Rit zelf aan een fiets koppelen (of de koppeling wissen met bike_id=None)."""
    cfg = load()
    for k in ride_keys:
        cfg.setdefault("assign", {}).pop(k, None)
        if bike_id:
            cfg["assign"][k] = bike_id
    return save(cfg)


def save(cfg):
    old = {b["id"]: b for b in load()["bikes"]}
    keep_assign = "assign" not in cfg
    cfg = _clean(cfg)
    if keep_assign:
        cfg["assign"] = _clean({"bikes": cfg["bikes"], "assign": load().get("assign")})["assign"]
    paths.ensure_dirs()
    FILE.write_text(json.dumps(cfg, indent=2, ensure_ascii=False))
    _drop_photos()
    return cfg


def _drop_photos():
    """Foto's uit een vorige versie weghalen: de fiets wordt altijd getekend, zonder merk of beeld van je eigen fiets."""
    if PHOTOS.is_dir():
        shutil.rmtree(PHOTOS, ignore_errors=True)


def import_bikes(data):
    """Fietsen (naam + uitzicht, eventueel onderdelen) overnemen uit een bestand; bestaande namen worden bijgewerkt."""
    cfg = load()
    by_name = {b["name"].lower(): b for b in cfg["bikes"]}
    for nb in (data.get("bikes") if isinstance(data, dict) else data) or []:
        name = str(nb.get("name") or "").strip()
        if not name:
            continue
        b = by_name.get(name.lower())
        if not b:
            b = new_bike(name, indoor=bool(nb.get("indoor")), outdoor=bool(nb.get("outdoor")))
            cfg["bikes"].append(b); by_name[name.lower()] = b
        b["look"] = {**(b.get("look") or {}), **(nb.get("look") or {})}
        for k in ("indoor", "outdoor"):
            if k in nb:
                b[k] = bool(nb[k])
        have = {(c["part"], c["name"]) for c in b["components"]}
        for c in nb.get("components") or []:
            if c.get("part") in TYPES and (c["part"], c.get("name", "")) not in have:
                b["components"].append(new_component(c["part"], c.get("name", ""), _d(c.get("installed")) or date.today(),
                                                     **{k: c[k] for k in ("counts", "limit_km", "limit_months", "start_km") if k in c}))
    return save(cfg)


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


# ---------- uitzicht ----------
LOOK_TYPES = ("tt", "aero", "road")
WHEELS = ("disc", "deep", "mid", "shallow")
ACCENT_PARTS = ("decal", "fork", "seatpost", "rims")
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def _clean_look(lk):
    """Hoe de getekende fiets eruitziet: type, kleuren, wielen, remmen. Nooit een merk of logo."""
    lk = lk if isinstance(lk, dict) else {}
    col = lambda v, d: v if isinstance(v, str) and _HEX.match(v) else d
    return {"type": lk.get("type") if lk.get("type") in LOOK_TYPES else "tt",
            "frame": col(lk.get("frame"), "#F2F4FB"), "accent": col(lk.get("accent"), "#E2621E"),
            "tape": col(lk.get("tape"), "#141C52"), "rim_decal": col(lk.get("rim_decal"), ""),
            "wheel_front": lk.get("wheel_front") if lk.get("wheel_front") in WHEELS[1:] else "deep",
            "wheel_rear": lk.get("wheel_rear") if lk.get("wheel_rear") in WHEELS else "disc",
            "brakes": "disc" if lk.get("brakes") == "disc" else "rim",
            "accent_parts": [x for x in (lk.get("accent_parts") or ["decal"]) if x in ACCENT_PARTS],
            "frame_style": "beam" if lk.get("frame_style") == "beam" else "diamond",
            "cockpit": lk.get("cockpit") if lk.get("cockpit") in ("tt", "drop") else "auto",
            "stays": lk.get("stays") if lk.get("stays") in ("high", "dropped", "none") else ""}


# ---------- ritten en kilometers ----------
CYCLING = ("cycling", "biking", "ride", "bike")


def is_indoor_type(t):
    t = (t or "").lower()
    return "indoor" in t or "virtual" in t or "trainer" in t


WEATHER = paths.HOME / "weather_cache.json"
GEAR_LINKS = paths.HOME / "gear_links.json"


def _read_json(p, default):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return default


def _garmin_api(backend):
    r = getattr(backend, "reader", None)
    return r if r is not None and hasattr(r, "bike_gear") else None


def garmin_bikes(backend):
    api = _garmin_api(backend)
    if not api:
        return []
    try:
        return api.bike_gear()
    except Exception as e:
        log.info("Fietsen uit Garmin niet leesbaar: %s", e)
        return []


def _gear_links(api, cfg):
    """Activiteit-id -> onze fiets, via de fiets die in Garmin aan de activiteit hangt. Eén aanroep per fiets."""
    links = _read_json(GEAR_LINKS, {})
    for b in cfg["bikes"]:
        if not b.get("garmin_uuid") or not api:
            continue
        try:
            for aid in api.gear_activity_ids(b["garmin_uuid"]):
                links[aid] = b["id"]
        except Exception as e:
            log.info("Activiteiten van fiets %s niet leesbaar: %s", b["name"], e)
    valid = {b["id"] for b in cfg["bikes"]}
    links = {k: v for k, v in links.items() if v in valid}
    paths.ensure_dirs()
    GEAR_LINKS.write_text(json.dumps(links))
    return links


def _weather(api, acts, budget=30):
    """Weer per buitenrit, één keer opgehaald en daarna bewaard."""
    cache = _read_json(WEATHER, {})
    todo = [a["id"] for a in acts if a["id"] not in cache]
    for aid in todo[:budget] if api else []:
        try:
            cache[aid] = api.activity_weather(aid)
        except Exception as e:
            log.info("Weer voor %s niet leesbaar: %s", aid, e)
            cache[aid] = None
    if todo and api:
        WEATHER.write_text(json.dumps(cache))
    return cache


def rides(backend, d_from, d_to, cfg=None):
    """Fietsritten in het bereik, elk één keer: Garmin plus lokale ritten die niet in Garmin staan.

    Per rit: de fiets (zelf gekozen > fiets in Garmin > binnen/buiten-regel) en het weer.
    """
    cfg = cfg or load()
    out, acts = [], []
    if backend is not None and backend.connected():
        try:
            acts = [a for a in backend.list_activities(d_from, d_to) if any(k in (a.get("type") or "").lower() for k in CYCLING)]
        except Exception as e:
            log.warning("Garmin-activiteiten voor slijtage: %s", e)
    api = _garmin_api(backend) if acts else None
    links = _gear_links(api, cfg) if api else _read_json(GEAR_LINKS, {})
    outdoor = [a for a in acts if not is_indoor_type(a.get("type"))]
    weather = _weather(api, outdoor) if outdoor else {}
    lo = datetime.combine(d_from, datetime.min.time(), timezone.utc)
    local = [r for r in plan.scan().values() if r["start"] >= lo and r.get("distance_m")]
    matched = plan.match(local, acts) if acts else {}
    by_gid = {gid: lk for lk, (gid, _) in matched.items()}
    for a in acts:
        keys = [f"g:{a['id']}"] + ([by_gid[a["id"]]] if a["id"] in by_gid else [])
        out.append({"keys": keys, "start": a["start"], "km": (a.get("distance_m") or 0) / 1000,
                    "indoor": is_indoor_type(a.get("type")), "src": "garmin", "power": a.get("avg_power"),
                    "garmin_bike": links.get(a["id"]), "weather": weather.get(a["id"])})
    for r in local:
        if r["key"] in matched or r.get("manufacturer") == "garmin":
            continue
        indoor = bool(r.get("virtual")) or r["source"] in ("mywhoosh", "cloud")
        out.append({"keys": [r["key"]], "start": r["start"], "km": r["distance_m"] / 1000, "indoor": indoor,
                    "src": r["source"], "garmin_bike": None, "weather": None, "power": r.get("avg_power")})
    return out


def assign(cfg, ride_list):
    """Fiets per rit: zelf gekozen, anders de fiets in Garmin, anders binnen/buiten-regel."""
    indoor_bike = next((b["id"] for b in cfg["bikes"] if b["indoor"]), None)
    outdoor_bike = next((b["id"] for b in cfg["bikes"] if b["outdoor"]), None)
    manual = cfg.get("assign") or {}
    for r in ride_list:
        own = next((manual[k] for k in r.get("keys", []) if k in manual), None)
        if own:
            r["bike"], r["by"] = own, "zelf"
        elif r.get("garmin_bike"):
            r["bike"], r["by"] = r["garmin_bike"], "garmin"
        else:
            r["bike"], r["by"] = (indoor_bike if r["indoor"] else outdoor_bike), "regel"
        r["day"] = r["start"].astimezone().date()
    return ride_list


def _add_months(d, m):
    y, mo = divmod(d.month - 1 + m, 12)
    return date(d.year + y, mo + 1, min(d.day, 28))


def compute(cfg, ride_list, today=None):
    """Per onderdeel: km (binnen/buiten), leeftijd, slijtage en geschatte vervangdatum."""
    today = today or date.today()
    assign(cfg, ride_list)
    wet_f = {**WET, **(cfg.get("wet_factors") or {})}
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
            f = wet_f.get(c["part"], 1.0)
            km_wet = sum(r["km"] for r in mine if (r.get("weather") or {}).get("wet"))
            wear = km + km_wet * (f - 1)                     # slijtage-km: natte km tellen zwaarder
            recent = sum(r["km"] * (f if (r.get("weather") or {}).get("wet") else 1) for r in mine if r["day"] > today - timedelta(days=56))
            per_day = recent / 56
            eta, eta_by = None, None
            pct = wear / c["limit_km"] if c.get("limit_km") else None
            if c.get("limit_km") and not c["retired"]:
                left = c["limit_km"] - wear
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
                              "km_wet": round(km_wet), "wear_km": round(wear), "wet_factor": f,
                              "avg_power": round(sum(r["power"] * r["km"] for r in mine if r.get("power")) / max(1e-9, sum(r["km"] for r in mine if r.get("power")))) if any(r.get("power") for r in mine) else None,
                              "rides": len(mine), "age_days": (end - start).days, "per_week": round(per_day * 7),
                              "pct": round(pct, 3) if pct is not None else None,
                              "eta": eta.isoformat() if eta else None, "eta_by": eta_by, "status": status,
                              "last_ride": max((r["day"] for r in mine), default=None)}
    return stats


def _weather_brief(w):
    return {k: w.get(k) for k in ("wet", "temp_c", "desc", "wind_kmh")} if w else None


def summary(backend, today=None):
    cfg = load()
    today = today or date.today()
    starts = [_d(c["installed"]) for b in cfg["bikes"] for c in b["components"]]
    d_from = max(min(starts + [today - timedelta(days=62)]), today - timedelta(days=3 * 365))
    rl = rides(backend, d_from, today, cfg) if cfg["bikes"] else []
    stats = compute(cfg, rl, today)
    bike_stats = {}
    for b in cfg["bikes"]:
        since = min((_d(c["installed"]) for c in b["components"]), default=None)
        mine = [r for r in rl if r["bike"] == b["id"] and (since is None or r["day"] >= since)]
        bike_stats[b["id"]] = {"km": round(sum(r["km"] for r in mine)), "rides": len(mine),
                               "km_indoor": round(sum(r["km"] for r in mine if r["indoor"])),
                               "km_wet": round(sum(r["km"] for r in mine if (r.get("weather") or {}).get("wet"))),
                               "since": (since or d_from).isoformat(), "last_ride": max((r["day"] for r in mine), default=None)}
    per_ride = {}
    for r in rl:
        if r["day"] >= today - timedelta(days=62):
            for k in r["keys"]:
                per_ride[k] = {"bike": r["bike"], "by": r["by"], "weather": _weather_brief(r.get("weather"))}
    return {"bikes": cfg["bikes"], "stats": stats, "bike_stats": bike_stats,
            "types": list(TYPES.values()), "rides": per_ride,
            "garmin_bikes": garmin_bikes(backend) if cfg["bikes"] else [],
            "counted_rides": len(rl), "since": d_from.isoformat(),
            "garmin": bool(backend is not None and backend.connected())}
