"""Impact op het lichaam: belasting (acuut vs chronisch), herstel en wat Garmin mist.

Alles hier beschrijft, het schrijft niets voor. De drempels voor de belastingsverhouding
(0,8 en 1,3) zijn een gangbare vuistregel uit de sportwetenschap, geen diagnose.
"""
from datetime import date, datetime, timedelta
from statistics import median

from . import plan as planmod

MISSING_STATES = {"new", "failed", "exported", "unverified"}
CYCLING = ("cycl", "ride", "biking", "bike")


def _is_cycling(a):
    return any(k in (a.get("type") or "").lower() for k in CYCLING)


def _day(iso):
    return datetime.fromisoformat(iso).date()


def load_per_minute(garmin_rows):
    """Jouw eigen verhouding belasting/minuut op fietsritten in Garmin (mediaan)."""
    ratios = [g["training_load"] / (g["duration_s"] / 60) for g in garmin_rows
              if g.get("training_load") and g.get("duration_s") and _is_cycling(g)]
    if len(ratios) < 3:
        ratios = [g["training_load"] / (g["duration_s"] / 60) for g in garmin_rows
                  if g.get("training_load") and g.get("duration_s")]
    return median(ratios) if len(ratios) >= 3 else None


def summary(d_to: date, backend, ledger):
    d_from = d_to - timedelta(days=27)
    p = planmod.build_plan(d_from, d_to, backend, ledger)
    rows = p["rows"]
    garmin_rows = [r["garmin"] for r in rows if r.get("garmin")]
    lpm = load_per_minute(garmin_rows)

    days = {d_from + timedelta(days=i): {"load": 0.0, "missing": 0.0, "missing_n": 0} for i in range(28)}
    missing = []
    for r in rows:
        d = _day(r["start"])
        if d not in days:
            continue
        g = r.get("garmin")
        if g and g.get("training_load"):
            days[d]["load"] += g["training_load"]
        if r["kind"] == "local" and (r["state"] in MISSING_STATES or r.get("verify") == "no_load"):
            est = round(lpm * r["duration_s"] / 60) if lpm and r.get("duration_s") else None
            days[d]["missing"] += est or 0
            days[d]["missing_n"] += 1
            missing.append({"key": r["key"], "start": r["start"], "estimate": est,
                            "reason": "no_load" if r.get("verify") == "no_load" else r["state"]})

    series = [{"date": d.isoformat(), **v} for d, v in sorted(days.items())]
    last7 = series[-7:]
    acute = sum(x["load"] for x in last7)
    chronic = sum(x["load"] for x in series) / 4
    acute_full = acute + sum(x["missing"] for x in last7)
    chronic_full = chronic + sum(x["missing"] for x in series) / 4
    ratio = acute / chronic if chronic else None
    ratio_full = acute_full / chronic_full if chronic_full else None

    health, zones = [], None
    reader = getattr(backend, "reader", None)
    if reader is not None and hasattr(reader, "health") and backend.connected():
        try:
            health = reader.health(d_to - timedelta(days=13), d_to)
        except Exception:
            health = []
        try:
            zones = reader.hr_zones()
        except Exception:
            zones = None

    return {
        "to": d_to.isoformat(),
        "series": series,
        "acute": round(acute), "chronic": round(chronic), "ratio": ratio,
        "acute_full": round(acute_full), "chronic_full": round(chronic_full), "ratio_full": ratio_full,
        "load_per_min": lpm,
        "missing": missing,
        "health": health,
        "recovery": recovery(health),
        "zones": zones,
        "notes": notes(ratio, ratio_full, missing, recovery(health)),
        "source": (p.get("status") or {}).get("read", {}).get("source"),
    }


def _avg(v):
    v = [x for x in v if x]
    return sum(v) / len(v) if v else None


def recovery(health):
    if not health:
        return None
    last = lambda k: next((h.get(k) for h in reversed(health) if h.get(k)), None)
    week = health[-7:]
    r = {
        "hrv": last("hrv"), "hrv_low": last("hrv_low"), "hrv_high": last("hrv_high"),
        "hrv_status": last("hrv_status"),
        "rhr": last("rhr"), "rhr_avg": _avg([h.get("rhr") for h in week]),
        "sleep_score": last("sleep_score"), "sleep_s": last("sleep_s"),
        "bb_max": last("bb_max"),
    }
    for k in ("hrv", "rhr", "sleep_score", "bb_max"):
        r[k + "_series"] = [h.get(k) for h in health]
    return r


def ratio_zone(r):
    if r is None:
        return None
    return "low" if r < 0.8 else "ok" if r <= 1.3 else "high"


def notes(ratio, ratio_full, missing, rec):
    out = []
    n = len(missing)
    if n:
        est = sum(m["estimate"] or 0 for m in missing)
        txt = f"Garmin mist {n} {'rit' if n == 1 else 'ritten'} in zijn berekening"
        out.append({"level": "warn", "text": txt + (f", samen ongeveer {est} belasting." if est else ".") +
                    " Je echte belasting ligt hoger dan Garmin toont."})
    z, zf = ratio_zone(ratio), ratio_zone(ratio_full)
    if zf and zf != z and n:
        label = {"low": "lager dan", "ok": "in lijn met", "high": "duidelijk hoger dan"}[zf]
        out.append({"level": "info", "text": f"Met die ritten erbij ligt je belasting deze week {label} de voorbije vier weken."})
    elif z:
        text = {"low": "Je belasting deze week ligt lager dan de voorbije vier weken.",
                "ok": "Je belasting deze week ligt in lijn met de voorbije vier weken.",
                "high": "Je belasting stijgt deze week sneller dan je de voorbije vier weken gewend was."}[z]
        out.append({"level": "warn" if z == "high" else "info", "text": text})
    if rec:
        if rec.get("hrv") and rec.get("hrv_low") and rec["hrv"] < rec["hrv_low"]:
            extra = " terwijl je belasting stijgt" if (zf or z) == "high" else ""
            out.append({"level": "warn", "text": f"Je HRV van vannacht ligt onder je normale bereik{extra}. Je lichaam herstelt trager."})
        if rec.get("rhr") and rec.get("rhr_avg") and rec["rhr"] >= rec["rhr_avg"] + 3:
            out.append({"level": "warn", "text": f"Je rusthartslag ({rec['rhr']}) ligt hoger dan je weekgemiddelde ({rec['rhr_avg']:.0f})."})
    return out
