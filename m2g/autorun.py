"""Achtergrondcontrole: nieuwe ritten ophalen en (optioneel) veilig uploaden.

Gedeeld door de app (elk uur, stil), de daemon (Docker) en `mywhoosh-sync auto` (geplande taak).
Er gebeurt alleen iets zichtbaars als er effectief een nieuwe rit is.
"""
import logging
from datetime import date, datetime, timedelta, timezone

from . import garmin, plan
from .ledger import Ledger

log = logging.getLogger("m2g")


def fetch(days=14):
    """Nieuwe ritten uit MyWhoosh halen. Geeft de sleutels van nieuwe ritten terug (leeg als niets)."""
    from . import mywhoosh_cloud as mc
    if not mc.read_credentials():
        return []
    paths = mc.fetch_new(datetime.now(timezone.utc) - timedelta(days=days), plan.known_starts())
    keys = []
    if paths:
        rides = plan.scan()
        names = {p.name for p in paths}
        keys = [k for k, r in rides.items() if r["source"] == "cloud" and r["path"].split("/")[-1].split("\\")[-1] in names]
    return keys


def upload_new(days=14, backend=None, ledger=None):
    """Alleen ritten zonder enige match in Garmin uploaden. None als Garmin niet bereikbaar is."""
    backend = backend or garmin.make_backend()
    ledger = ledger or Ledger()
    if not backend.connected():
        log.error("Garmin niet gekoppeld: niets geüpload, om dubbels te vermijden.")
        return None
    d_to, d_from = date.today(), date.today() - timedelta(days=days)
    p = plan.build_plan(d_from, d_to, backend, ledger)
    keys = {r["key"] for r in p["rows"] if r["state"] == "new" and not r.get("match")}
    if not keys:
        return []
    results = plan.execute(keys, d_from, d_to, backend, ledger)
    for r in results:
        log.info("%s %s %s load=%s", r["key"], r["status"], r.get("verify") or "", r.get("training_load"))
    return results


def cycle(days=14, auto_upload=False, backend=None, ledger=None):
    """Eén controle. Geeft een samenvatting voor de meldingen."""
    from . import mywhoosh_cloud as mc
    out = {"found": [], "uploaded": [], "error": None, "busy": False}
    try:
        out["found"] = fetch(days)
        if out["found"]:
            log.info("MyWhoosh: %d nieuwe rit(ten) gevonden", len(out["found"]))
    except mc.MyWhooshBusy as e:
        # je rijdt: geen fout, gewoon straks opnieuw (zie BUSY_RETRY in de server)
        out["busy"] = True
        log.info("MyWhoosh: %s", e)
    except mc.MyWhooshError as e:
        out["error"] = f"{e}"
        log.error("MyWhoosh (%s): %s", e.step, e)
    if auto_upload:
        res = upload_new(days, backend, ledger)
        if res is None:
            out["error"] = out["error"] or "Garmin niet gekoppeld"
        else:
            out["uploaded"] = [r for r in res if r["status"] in ("uploaded", "exported")]
    return out
