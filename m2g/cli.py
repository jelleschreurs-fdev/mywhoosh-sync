"""Opdrachtregel. Zonder argumenten start de web-UI."""
import argparse
import logging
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
    _setup_logging()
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
    d = sub.add_parser("device", help="FIT markeren als Garmin-toestel, zodat Garmin belasting berekent")
    d.add_argument("name", help="bv. edge1040, of 'uit'")
    w = sub.add_parser("watch", help="automatisch uploaden na elke MyWhoosh-rit")
    w.add_argument("--interval", type=int, default=60)
    a = ap.parse_args(argv)
    if a.cmd in (None, "ui"):
        from .server import serve
        serve(port=getattr(a, "port", 8787), open_browser=not getattr(a, "no_browser", False))
    else:
        {"sync": cmd_sync, "key": cmd_key, "login": cmd_login, "device": cmd_device, "status": cmd_status, "watch": cmd_watch}[a.cmd](a)


if __name__ == "__main__":
    main()
