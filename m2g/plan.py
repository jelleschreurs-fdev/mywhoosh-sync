"""Plan = jouw lokale ritten naast Garmin gelegd. Eerst bekijken, dan pas uitvoeren."""
import json
import logging
import shutil
import time
from datetime import timezone
from pathlib import Path

from . import fitio, paths
from .ledger import DONE, Ledger

log = logging.getLogger("m2g")
EXACT_S = 120          # starttijd binnen ±2 min = dezelfde rit
OVERLAP_RATIO = 0.5    # of: minstens 50% overlap in tijd (bv. horloge later gestart)
SOURCE_RANK = {"mywhoosh": 0, "archive": 1, "cloud": 1.5, "inbox": 2}
CACHE = paths.HOME / "scan_cache_v2.json"  # nieuwe versie bij nieuwe samenvattingsvelden


def ride_key(start):
    return start.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------- scannen ----------
def _files():
    out = []
    mw = paths.mywhoosh_dir()
    if mw:
        out += [(f, "mywhoosh") for f in mw.glob("MyNewActivity-*.fit")]
    out += [(f, "archive") for f in paths.ARCHIVE.glob("*.fit")]
    out += [(f, "cloud") for f in (paths.HOME / "cloud").glob("*.fit")]
    out += [(f, "inbox") for f in paths.INBOX.rglob("*")
            if f.is_file() and f.name.lower().endswith((".fit", ".fit.gz"))]
    return out


def _load_cache():
    try:
        return json.loads(CACHE.read_text())
    except Exception:
        return {}


def _summary_to_json(s):
    d = dict(s)
    d["start"] = d["start"].isoformat() if d["start"] else None
    return d


def _summary_from_json(d):
    from datetime import datetime
    d = dict(d)
    d["start"] = datetime.fromisoformat(d["start"]) if d["start"] else None
    return d


def scan():
    """Alle lokale ritten, ontdubbeld op starttijd. MyWhoosh-ritten worden gearchiveerd."""
    paths.ensure_dirs()
    cache, dirty = _load_cache(), False
    rides = {}
    for f, source in _files():
        st = f.stat()
        ck = f"{f}|{st.st_mtime_ns}|{st.st_size}"
        if ck in cache:
            s = _summary_from_json(cache[ck])
        else:
            try:
                s = fitio.summarize(fitio.read_fit(f))
            except Exception as e:
                log.warning("Onleesbaar: %s (%s)", f.name, e)
                continue
            cache[ck] = _summary_to_json(s)
            dirty = True
        if not s["start"]:
            continue
        key = ride_key(s["start"])
        if source == "mywhoosh":
            stamp = s["start"].astimezone().strftime("%Y-%m-%d_%H%M%S")
            dest = paths.ARCHIVE / f"{stamp}.fit"
            if not dest.exists():
                shutil.copy2(f, dest)
                log.info("Gearchiveerd: %s", dest.name)
        prev = rides.get(key)
        if prev is None or SOURCE_RANK[source] < SOURCE_RANK[prev["source"]]:
            rides[key] = {**s, "key": key, "source": source, "path": str(f)}
    if dirty:
        CACHE.write_text(json.dumps(cache))
    return rides


# ---------- matchen ----------
def _overlap(a_start, a_dur, b_start, b_dur):
    if not a_dur or not b_dur:
        return 0.0
    a0, a1 = a_start.timestamp(), a_start.timestamp() + a_dur
    b0, b1 = b_start.timestamp(), b_start.timestamp() + b_dur
    inter = max(0.0, min(a1, b1) - max(a0, b0))
    return inter / min(a_dur, b_dur)


def match(rides, garmin_acts):
    """Koppel elke lokale rit aan hoogstens één Garmin-activiteit (dichtste eerst)."""
    pairs = []
    for r in rides:
        for g in garmin_acts:
            diff = abs((r["start"] - g["start"]).total_seconds())
            ov = _overlap(r["start"], r["duration_s"], g["start"], g["duration_s"])
            if diff <= EXACT_S:
                pairs.append((0, diff, r["key"], g["id"], "exact"))
            elif ov >= OVERLAP_RATIO:
                pairs.append((1, diff, r["key"], g["id"], "overlap"))
    pairs.sort()
    used_r, used_g, result = set(), set(), {}
    for _, _, rk, gid, kind in pairs:
        if rk in used_r or gid in used_g:
            continue
        used_r.add(rk)
        used_g.add(gid)
        result[rk] = (gid, kind)
    return result


# ---------- plan ----------
def _iso_local(dt):
    return dt.astimezone().isoformat(timespec="seconds") if dt else None


def build_plan(d_from, d_to, backend, ledger: Ledger):
    all_rides = scan()
    rides = [r for r in all_rides.values()
             if d_from <= r["start"].astimezone().date() <= d_to]
    garmin_acts, garmin_error = [], None
    if backend.connected():
        try:
            garmin_acts = backend.list_activities(d_from, d_to)
        except Exception as e:
            garmin_error = str(e)[:300]
    gmap = {g["id"]: g for g in garmin_acts}
    reading_ok = backend.connected() and not garmin_error
    has_load = getattr(getattr(backend, "reader", None), "name", "") in ("personal_api", "garmin_login")
    matches = match(rides, garmin_acts)

    rows = []
    for r in sorted(rides, key=lambda x: x["start"]):
        led = ledger.get(r["key"])
        m = matches.get(r["key"])
        g = gmap.get(m[0]) if m else None
        if led and led.get("garmin_id") in gmap and not g:  # na upload: koppel op Garmin-ID
            g, m = gmap[led["garmin_id"]], (led["garmin_id"], "exact")
        verify = None
        if led and led["status"] in ("uploaded", "duplicate"):
            if g:
                verify = "verified" if g.get("training_load") else (
                    "no_load" if has_load else "verified")
                state = "done"
            elif reading_ok:
                verify, state = "pending", "unverified"
            else:
                state = "done"
        elif led and led["status"] in DONE:
            state = "done" if led["status"] == "in_garmin" else led["status"]
        elif g:
            state = "in_garmin"
        elif r["source"] == "inbox" and r["manufacturer"] == fitio.GARMIN_MANUFACTURER:
            state = "garmin_device"
        elif led and led["status"] in ("exported", "failed"):
            state = led["status"]
        else:
            state = "new"
        rows.append({
            "kind": "local", "key": r["key"], "start": _iso_local(r["start"]),
            "duration_s": r["duration_s"], "distance_m": r["distance_m"],
            "avg_power": r["avg_power"], "avg_hr": r["avg_hr"], "sport": r["sport"],
            "source": r["source"], "file": Path(r["path"]).name,
            "avg_power_missing": r.get("avg_power_missing", False),
            "sub_sport": r.get("sub_sport"), "virtual": r.get("virtual", False),
            "np": r.get("np"), "max_power": r.get("max_power"),
            "calories": r.get("calories"), "ascent_m": r.get("ascent_m"),
            "ledger": led, "state": state, "verify": verify,
            "match": m[1] if m else None,
            "garmin": _garmin_row(g),
        })
    matched_ids = {r["garmin"]["id"] for r in rows if r.get("garmin")}
    for g in garmin_acts:
        if g["id"] in matched_ids:
            continue
        if not (d_from <= g["start"].astimezone().date() <= d_to):
            continue
        rows.append({"kind": "garmin", "key": f"g:{g['id']}", "start": _iso_local(g["start"]),
                     "state": "garmin_only", "garmin": _garmin_row(g)})
    rows.sort(key=lambda x: x["start"])
    return {
        "rows": rows,
        "backend": backend.name,
        "can_upload": backend.can_upload,
        "garmin_connected": backend.connected(),
        "garmin_error": garmin_error,
        "status": backend.status() if hasattr(backend, "status") else None,
        "mywhoosh_dir": str(paths.mywhoosh_dir() or ""),
        "home": str(paths.HOME),
        "device": paths.device_setting(),
        "device_from_env": bool(__import__("os").environ.get("M2G_DEVICE")),
        "mywhoosh": _mywhoosh_status(),
    }


def _mywhoosh_status():
    from . import mywhoosh_cloud
    try:
        return mywhoosh_cloud.status()
    except Exception:
        return None


def known_starts():
    return [r["start"] for r in scan().values()]


def _garmin_row(g):
    if not g:
        return None
    return {**g, "start": _iso_local(g["start"])}


# ---------- uitvoeren ----------
def execute(keys, d_from, d_to, backend, ledger: Ledger, delay=2.0, verify_wait=8.0):
    """Voer het plan uit voor de gekozen ritten. Herberekent eerst het plan (geen blinde upload)."""
    plan = build_plan(d_from, d_to, backend, ledger)
    rides = scan()
    results = []
    for row in plan["rows"]:
        if row["kind"] != "local" or row["key"] not in keys:
            continue
        key = row["key"]
        if row["state"] == "in_garmin":
            ledger.set(key, "in_garmin", row["file"], (row["garmin"] or {}).get("id"),
                       f"Overeenkomst ({row['match']})")
            results.append({"key": key, "status": "in_garmin"})
            continue
        if row["state"] not in ("new", "failed", "exported"):
            results.append({"key": key, "status": "skipped", "detail": row["state"]})
            continue
        src = Path(rides[key]["path"])
        stamp = rides[key]["start"].astimezone().strftime("%Y-%m-%d_%H%M%S")
        out = paths.CLEAN / f"{stamp}.fit"
        try:
            dev = paths.device_setting()
            if dev and dev.startswith("onbekend:"):
                ledger.set(key, "failed", src, None, f"M2G_DEVICE '{dev[9:]}' is geen gekend toestel")
                results.append({"key": key, "status": "failed", "detail": "onbekend toestel"})
                continue
            fitio.clean_fit(fitio.read_fit(src), out, device=dev)
        except Exception as e:
            log.warning("Opschonen mislukt voor %s, origineel gebruikt: %s", src.name, e)
            fitio.write_plain(src, out)
        status, gid, detail = backend.upload(out)
        ledger.set(key, status, src, gid, detail)
        log.info("%s -> %s %s", key, status, detail or "")
        results.append({"key": key, "status": status, "garmin_id": gid, "detail": detail})
        if backend.can_upload:
            time.sleep(delay)

    uploaded = [r["key"] for r in results if r["status"] in ("uploaded", "duplicate")]
    if uploaded and backend.connected():
        time.sleep(verify_wait)  # Garmin verwerkt een import niet meteen
        try:
            after = {r["key"]: r for r in build_plan(d_from, d_to, backend, ledger)["rows"]}
            for r in results:
                row = after.get(r["key"])
                if row:
                    r["verify"] = row.get("verify")
                    r["training_load"] = (row.get("garmin") or {}).get("training_load")
        except Exception as e:
            log.warning("Verificatie na upload mislukt: %s", e)
    return results
