"""Opdrachtregel. Zonder argumenten start de web-UI."""
import argparse
import logging
import os
import sys
import time
from datetime import date, timedelta

from . import garmin, paths, plan
from .ledger import Ledger

LABELS = {
    "new": "nieuw", "failed": "mislukt", "exported": "klaargezet", "in_garmin": "al in Garmin",
    "done": "geüpload", "garmin_device": "Garmin-toestel", "ignored": "genegeerd",
    "garmin_only": "alleen in Garmin", "unverified": "geüpload, niet teruggevonden",
}


def _setup_logging():
    paths.ensure_dirs()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.StreamHandler(), logging.FileHandler(paths.LOG)])


def _print_plan(p):
    print(f"Garmin: {p['backend']} ({'gekoppeld' if p['garmin_connected'] else 'niet gekoppeld'})")
    if p["garmin_error"]:
        print(f"  Fout: {p['garmin_error']}")
    for r in p["rows"]:
        g = (r.get("garmin") or {}).get("name", "")
        src = r.get("source", "garmin")
        print(f"  {r['start'][:16].replace('T', ' ')}  {LABELS[r['state']]:<17} {src:<9} {g}")


def cmd_sync(a):
    backend, ledger = garmin.make_backend(a.backend), Ledger()
    p = plan.build_plan(a.d_from, a.d_to, backend, ledger)
    _print_plan(p)
    keys = {r["key"] for r in p["rows"] if r["state"] in ("new", "failed")}
    if not keys:
        print("Niets te doen.")
        return
    verb = "uploaden" if backend.can_upload else "klaarzetten in " + str(paths.TO_UPLOAD)
    if a.dry_run:
        print(f"Dry run: {len(keys)} rit(ten) zouden {verb}.")
        return
    if not a.yes and input(f"{len(keys)} rit(ten) {verb}? [j/N] ").strip().lower() not in ("j", "y", "ja"):
        return
    for r in plan.execute(keys, a.d_from, a.d_to, backend, ledger):
        v = {"verified": "teruggevonden in Garmin", "no_load": "in Garmin, ZONDER trainingsbelasting",
             "pending": "nog niet zichtbaar in Garmin"}.get(r.get("verify"), "")
        tl = f" (load {r['training_load']:.0f})" if r.get("training_load") else ""
        print(f"  {r['key']}  {r['status']}  {v}{tl}  {r.get('detail') or ''}")


def cmd_key(a):
    from getpass import getpass
    key = getpass("Garmin Personal API-key (wordt niet getoond): ").strip()
    garmin.save_personal_key(key)
    garmin.PersonalApiReader(key)._token()
    print("Key werkt en is bewaard in", garmin.ENV_FILE)


def cmd_login(a):
    from getpass import getpass
    g = garmin.GarminUploader()
    r = g.login(input("Garmin e-mail: "), getpass("Garmin wachtwoord: "))
    if r == "needs_mfa":
        g.mfa(input("MFA-code: "))
    print("Ingelogd. Token bewaard in", paths.TOKENS)


def cmd_device(a):
    from . import fitio
    f = paths.HOME / "device"
    if a.name == "uit":
        f.unlink(missing_ok=True)
        print("Toestel wordt niet meer aangepast; bestanden blijven als MyWhoosh.")
        return
    if a.name not in fitio.DEVICES:
        sys.exit(f"Onbekend toestel. Kies uit: {', '.join(fitio.DEVICES)} of 'uit'.")
    paths.ensure_dirs()
    f.write_text(a.name)
    print(f"Ritten worden voortaan geüpload als {a.name} (Garmin product {fitio.DEVICES[a.name]}).")


def cmd_mw_login(a):
    from getpass import getpass
    from . import mywhoosh_cloud as mc
    mc.save_credentials(input("MyWhoosh e-mail: "), getpass("MyWhoosh wachtwoord: "))
    mc.Client().login(force=True)
    print("Ingelogd bij MyWhoosh. Gegevens staan afgeschermd in", paths.HOME / ".env.local")


def cmd_mw_test(a):
    from datetime import datetime, timedelta, timezone
    from . import mywhoosh_cloud as mc
    c = mc.Client()
    c.login()
    acts = c.activities(datetime.now(timezone.utc) - timedelta(days=60), max_pages=1, limit=5)
    st = mc.status()
    print(f"Ingelogd. {len(acts)} recente ritten:")
    for x in acts[:5]:
        when = x["start"].astimezone().strftime("%Y-%m-%d %H:%M") if x["start"] else "geen datum"
        print(f"  {when}  {x['name'] or ''}  bestand={'ja' if x['file_id'] else 'nee'}")
    print(f"Datumveld: {st['date_field'] or 'niet gevonden'}")
    if acts and not st["date_field"]:
        print("Velden in het antwoord:", ", ".join(acts[0]["raw_keys"]))


def run_auto(days=14):
    """Nieuwe ritten ophalen en alleen zonder enige match uploaden. Geeft True als alles kon lopen."""
    from datetime import date, datetime, timedelta, timezone
    from . import mywhoosh_cloud as mc
    d_to, d_from = date.today(), date.today() - timedelta(days=days)
    if mc.read_credentials():
        try:
            new = mc.fetch_new(datetime.now(timezone.utc) - timedelta(days=days), plan.known_starts())
            logging.info("MyWhoosh: %d nieuwe rit(ten) opgehaald", len(new))
        except mc.MyWhooshError as e:
            logging.error("MyWhoosh (%s): %s", e.step, e)
    backend, ledger = garmin.make_backend(), Ledger()
    if not backend.connected():
        logging.error("Garmin niet gekoppeld: niets geüpload, om dubbels te vermijden.")
        return False
    p = plan.build_plan(d_from, d_to, backend, ledger)
    keys = {r["key"] for r in p["rows"] if r["state"] == "new" and not r.get("match")}
    if not keys:
        logging.info("Niets nieuw om te uploaden.")
        return True
    for r in plan.execute(keys, d_from, d_to, backend, ledger):
        logging.info("%s %s %s load=%s", r["key"], r["status"], r.get("verify") or "", r.get("training_load"))
    return True


def cmd_daemon(a):
    """Voor Docker of een server die altijd aanstaat: de app plus automatisch ophalen om de zoveel uur."""
    import threading
    from .server import serve

    def loop():
        time.sleep(a.first_delay)
        while True:
            try:
                run_auto(a.days)
            except Exception:
                logging.exception("Automatische run mislukt")
            time.sleep(a.every * 3600)

    threading.Thread(target=loop, daemon=True, name="auto").start()
    logging.info("Automatisch ophalen elke %s uur; app op poort %s", a.every, a.port)
    serve(port=a.port, open_browser=False)


def cmd_auto(a):
    """Voor de geplande taak: nieuwe ritten ophalen en alleen zonder enige match uploaden."""
    if not run_auto(a.days):
        sys.exit(2)


def cmd_schedule(a):
    from . import schedule
    if a.action == "remove":
        print(schedule.remove())
    elif a.action == "show":
        print(schedule.task_xml() if sys.platform == "win32" else schedule.cron_line())
    else:
        print(schedule.install(times=a.times.split(",")))


def cmd_status(a):
    for r in Ledger().all():
        print(f"{r['key']}  {r['status']:<13} {r['garmin_id'] or '':<12} {(r['detail'] or '')[:60]}")


def cmd_watch(a):
    mw = paths.mywhoosh_dir()
    if not mw:
        sys.exit("MyWhoosh-map niet gevonden. Zet M2G_MYWHOOSH_DIR als hij elders staat.")
    print(f"Wacht op nieuwe ritten in {mw} (Ctrl+C om te stoppen)")
    last = {f: f.stat().st_mtime for f in mw.glob("MyNewActivity-*.fit")}
    while True:
        time.sleep(a.interval)
        now = {f: f.stat().st_mtime for f in mw.glob("MyNewActivity-*.fit")}
        changed = [f for f, t in now.items() if last.get(f) != t and time.time() - t > 60]
        if not changed:
            continue
        last.update({f: now[f] for f in changed})
        try:
            backend, ledger = garmin.make_backend(), Ledger()
            today = date.today()
            p = plan.build_plan(today - timedelta(days=1), today, backend, ledger)
            keys = {r["key"] for r in p["rows"] if r["state"] == "new"}
            if keys:
                plan.execute(keys, today - timedelta(days=1), today, backend, ledger)
        except Exception as e:
            logging.error("Watch-fout: %s", e)


def main(argv=None):
    from . import envfile
    used = envfile.load()
    _setup_logging()
    if used:
        logging.debug("Instellingen gelezen uit %s", ", ".join(used))
    ap = argparse.ArgumentParser(prog="mywhoosh-sync",
                                 description="MyWhoosh-ritten controleerbaar naar Garmin Connect.")
    sub = ap.add_subparsers(dest="cmd")
    u = sub.add_parser("ui", help="web-UI starten (standaard)")
    u.add_argument("--port", type=int, default=8787)
    u.add_argument("--no-browser", action="store_true")
    s = sub.add_parser("sync", help="plan tonen en uitvoeren")
    s.add_argument("--from", dest="d_from", type=date.fromisoformat, default=date.today().replace(day=1))
    s.add_argument("--to", dest="d_to", type=date.fromisoformat, default=date.today())
    s.add_argument("--dry-run", action="store_true")
    s.add_argument("--yes", "-y", action="store_true", help="niet bevestigen")
    s.add_argument("--backend", choices=["auto", "personal", "garmin", "csv"], default="auto",
                   help="waarmee Garmin gelezen wordt")
    sub.add_parser("key", help="Garmin Personal API-key instellen (lezen, officieel)")
    sub.add_parser("login", help="inloggen bij Garmin voor uploads (onofficieel)")
    sub.add_parser("status", help="ledger tonen")
    sub.add_parser("mywhoosh-login", help="MyWhoosh-account instellen voor automatisch ophalen")
    sub.add_parser("mywhoosh-test", help="inloggen bij MyWhoosh en je laatste ritten tonen")
    sc = sub.add_parser("schedule", help="geplande taak installeren, tonen of verwijderen")
    sc.add_argument("action", choices=["install", "show", "remove"], nargs="?", default="install")
    sc.add_argument("--times", default="12:00,21:30", help="vaste tijden, bv. 12:00,21:30")
    dm = sub.add_parser("daemon", help="app plus automatisch ophalen, voor Docker of een server")
    dm.add_argument("--port", type=int, default=int(os.environ.get("M2G_PORT", 8787)))
    dm.add_argument("--every", type=float, default=float(os.environ.get("M2G_EVERY_HOURS", 3)))
    dm.add_argument("--days", type=int, default=14)
    dm.add_argument("--first-delay", type=int, default=60)
    au = sub.add_parser("auto", help="voor de geplande taak: ophalen en veilig uploaden")
    au.add_argument("--days", type=int, default=14)
    d = sub.add_parser("device", help="FIT markeren als Garmin-toestel, zodat Garmin belasting berekent")
    d.add_argument("name", help="bv. edge1040, of 'uit'")
    w = sub.add_parser("watch", help="automatisch uploaden na elke MyWhoosh-rit")
    w.add_argument("--interval", type=int, default=60)
    a = ap.parse_args(argv)
    if a.cmd in (None, "ui"):
        from .server import serve
        serve(port=getattr(a, "port", 8787), open_browser=not getattr(a, "no_browser", False))
    else:
        {"sync": cmd_sync, "key": cmd_key, "login": cmd_login, "device": cmd_device, "status": cmd_status,
         "mywhoosh-login": cmd_mw_login, "mywhoosh-test": cmd_mw_test, "auto": cmd_auto, "daemon": cmd_daemon, "schedule": cmd_schedule, "watch": cmd_watch}[a.cmd](a)


if __name__ == "__main__":
    main()
