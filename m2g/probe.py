"""Inventaris: welke gegevens zijn er echt beschikbaar voor de coach?

Bewaart per Garmin-bron alleen of ze antwoordt, welke velden erin zitten en hoeveel items.
Geen waarden uit Garmin. Uit je eigen FIT-bestanden wel je beste vermogens, want die
heeft de coach nodig om je drempel (CP) te schatten. Alles blijft lokaal.
"""
import json
from pathlib import Path
from datetime import date, datetime, timedelta, timezone

from . import fitio, paths

REPORT = paths.HOME / "probe.json"
CP_DURATIONS = (180, 420, 720, 1200)          # 3, 7, 12 en 20 min (zie onderzoek stap 1)
RPE_KEYS = ("directWorkoutRpe", "directWorkoutFeel")


def _keys(obj, prefix="", depth=2, out=None):
    """Veldnamen (geneste met punt), zonder waarden."""
    out = [] if out is None else out
    if isinstance(obj, list):
        if obj:
            _keys(obj[0], prefix + "[]", depth, out)
        return out
    if isinstance(obj, dict):
        for k, v in obj.items():
            name = f"{prefix}.{k}" if prefix else k
            out.append(name)
            if depth > 1 and isinstance(v, (dict, list)):
                _keys(v, name, depth - 1, out)
    return out


def _count(obj):
    return len(obj) if isinstance(obj, list) else (1 if obj else 0)


def _check(reader, name, path, params=None):
    try:
        data = reader._raw(path, params)
    except Exception as e:  # elke fout is een antwoord: deze bron is er (nog) niet
        return {"name": name, "ok": False, "error": f"{type(e).__name__}: {str(e)[:120]}"}
    keys = _keys(data)
    return {"name": name, "ok": data not in (None, [], {}), "items": _count(data), "keys": keys[:300]}


def garmin_checks(reader, today: date):
    d = today.isoformat()
    y, m0 = today.year, today.month - 1
    checks = [
        ("Trainingsstatus", f"/metrics-service/metrics/trainingstatus/aggregated/{d}", None),
        ("Trainingsgereedheid", f"/metrics-service/metrics/trainingreadiness/{d}", None),
        ("HRV vannacht", f"/hrv-service/hrv/{d}", None),
        ("VO2max", f"/metrics-service/metrics/maxmet/daily/{d}/{d}", None),
        ("FTP fietsen", "/biometric-service/biometric/latestFunctionalThresholdPower/CYCLING", None),
        ("Vermogenszones", "/biometric-service/powerZones", None),
        ("Hartslagzones", "/biometric-service/heartRateZones/v2", None),
        ("Activiteiten (velden)", "/activitylist-service/activities/search/activities", {"start": 0, "limit": 1}),
        ("Belastingsbalans", f"/metrics-service/metrics/trainingloadbalance/latest/{d}", None),
        ("Agenda deze maand", f"/calendar-service/year/{y}/month/{m0}", None),
    ]
    out = [_check(reader, n, p, q) for n, p, q in checks]
    out.append(_activity_feel(reader))
    for c in out:
        c["source"] = getattr(reader, "name", "?")
    return out


def _readers(backend):
    """De officiële Personal API én de Garmin-login, als ze er allebei zijn: ze geven niet hetzelfde."""
    from . import garmin
    out = []
    if backend and backend.reader and backend.connected():
        out.append(backend.reader)
    up = getattr(backend, "uploader", None)
    if up is not None and getattr(up, "connected", lambda: False)() and not any(r.name == "garmin_login" for r in out):
        out.append(garmin.LoginReader(up))
    return out


def _activity_feel(reader, n=20):
    """Vult je op je toestel inspanning en gevoel in? Kijk bij je laatste activiteiten."""
    try:
        acts = reader._raw("/activitylist-service/activities/search/activities",
                           {"start": 0, "limit": n}) or []
    except Exception as e:
        return {"name": "Gevoel per activiteit", "ok": False, "error": f"{type(e).__name__}: {str(e)[:120]}"}
    with_feel, checked, keys = 0, 0, []
    for a in acts[:n]:
        checked += 1
        if any(a.get(k) is not None for k in RPE_KEYS):
            with_feel += 1
            continue
        aid = a.get("activityId")
        if aid and checked <= 5:  # in de lijst ontbreekt het soms; het detail van een paar nakijken
            try:
                det = reader._raw(f"/activity-service/activity/{aid}") or {}
                s = det.get("summaryDTO") or {}
                keys = keys or [k for k in s if "Workout" in k or "rpe" in k.lower() or "feel" in k.lower()]
                if any(s.get(k) is not None for k in RPE_KEYS):
                    with_feel += 1
            except Exception:
                pass
    return {"name": "Gevoel per activiteit", "ok": with_feel > 0, "items": checked,
            "with_feel": with_feel, "keys": keys}


# ---------- eigen ritten ----------
def best_powers(watts, durations=CP_DURATIONS):
    """Hoogste gemiddelde vermogen over elke duur (1 meting per seconde), None als de rit te kort is."""
    best = {}
    cum = [0]
    for w in watts:
        cum.append(cum[-1] + (w or 0))
    for d in durations:
        if len(watts) < d:
            best[d] = None
            continue
        best[d] = round(max(cum[i + d] - cum[i] for i in range(len(watts) - d + 1)) / d)
    return best


def estimate_cp(best):
    """CP en W' uit P = W'/t + CP (lineair in 1/t), alleen met inspanningen van 2 min of langer."""
    pts = [(1 / t, p) for t, p in best.items() if p and t >= 120]
    if len(pts) < 3:
        return None
    n = len(pts)
    mx = sum(x for x, _ in pts) / n
    my = sum(y for _, y in pts) / n
    sxx = sum((x - mx) ** 2 for x, _ in pts)
    if not sxx:
        return None
    slope = sum((x - mx) * (y - my) for x, y in pts) / sxx
    cp, wprime = my - slope * mx, slope
    if cp <= 0 or wprime <= 0:
        return None
    return {"cp": round(cp), "w_prime_kj": round(wprime / 1000, 1)}


def _watts(path):
    fit = fitio.read_fit(Path(path))
    rows = []
    for r in fit.records:
        m = r.message
        if getattr(m, "timestamp", None) is not None and hasattr(m, "power"):
            rows.append((m.power, getattr(m, "heart_rate", None)))
    return [p for p, _ in rows], any(h for _, h in rows), any(p for p, _ in rows)


def ride_inventory(rides, today: date, days=90):
    since = datetime.combine(today - timedelta(days=days), datetime.min.time(), timezone.utc)
    best = {d: None for d in CP_DURATIONS}
    n = with_power = with_hr = 0
    for r in rides:
        start = r.get("start")
        if not start or start < since:
            continue
        try:
            watts, has_hr, has_power = _watts(r["path"])
        except Exception:
            continue
        n += 1
        with_hr += has_hr
        if not has_power:
            continue
        with_power += 1
        for d, p in best_powers(watts).items():
            if p and (best[d] is None or p > best[d]):
                best[d] = p
    return {"days": days, "rides": n, "with_power": with_power, "with_hr": with_hr,
            "best_w": {f"{d // 60} min": p for d, p in best.items()}, "cp_estimate": estimate_cp(best)}


_AUTO = object()


def run(backend=_AUTO, rides=None, today=None):
    """backend=None: Garmin overslaan (tests); standaard de gekoppelde Garmin-bron."""
    from . import garmin, plan
    today = today or date.today()
    backend = garmin.make_backend() if backend is _AUTO else backend
    report = {"date": today.isoformat(), "garmin_source": backend.name if backend else None}
    readers = _readers(backend)
    if readers:
        report["garmin"] = [c for r in readers for c in garmin_checks(r, today)]
    else:
        report["garmin"] = []
        report["garmin_note"] = "Garmin niet gekoppeld; alleen eigen ritten nagekeken."
    rides = list(plan.scan().values()) if rides is None else rides
    report["rides"] = ride_inventory(rides, today)
    paths.ensure_dirs()
    REPORT.write_text(json.dumps(report, indent=2, ensure_ascii=False))
    return report


def text(report):
    """Korte samenvatting voor de terminal."""
    lines = [f"Inventaris {report['date']} (Garmin via {report['garmin_source'] or 'niets'})", ""]
    src = None
    for c in report["garmin"]:
        if c.get("source") != src:
            src = c.get("source")
            lines.append(f" via {src}:")
        mark = "ja " if c["ok"] else "nee"
        extra = f" ({c['with_feel']}/{c['items']} met gevoel)" if "with_feel" in c else ""
        lines.append(f"  {mark}  {c['name']}{extra}" + (f"  [{c['error']}]" if c.get("error") else ""))
    if report.get("garmin_note"):
        lines.append("  " + report["garmin_note"])
    r = report["rides"]
    lines += ["", f"Eigen ritten laatste {r['days']} dagen: {r['rides']}, met vermogen {r['with_power']}, "
              f"met hartslag {r['with_hr']}",
              "  Beste vermogens: " + ", ".join(f"{k} {v or '-'} W" for k, v in r["best_w"].items())]
    cp = r["cp_estimate"]
    lines.append(f"  Geschatte CP: {cp['cp']} W (W' {cp['w_prime_kj']} kJ)" if cp else "  CP: te weinig data")
    lines.append(f"\nVolledig rapport: {REPORT}")
    return "\n".join(lines)
