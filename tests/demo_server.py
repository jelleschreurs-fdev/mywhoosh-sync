"""Demo: UI met synthetische ritten en een nep-Garmin. `python tests/demo_server.py`"""
import gzip
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

root = Path(tempfile.mkdtemp(prefix="m2g-demo-"))
os.environ["M2G_HOME"] = str(root / "data")
os.environ["M2G_MYWHOOSH_DIR"] = str(root / "mywhoosh")
(root / "mywhoosh").mkdir()
sys.path.insert(0, str(Path(__file__).parent))

from make_fit import make_fit  # noqa: E402
from m2g import garmin, paths, server  # noqa: E402

paths.ensure_dirs()
utc = timezone.utc
now = datetime.now(utc).replace(hour=17, minute=0, second=0, microsecond=0)
make_fit(root / "mywhoosh" / "MyNewActivity-5.4.1.fit", now - timedelta(days=1), minutes=52, power=215)
inbox = paths.INBOX / "strava_export" / "activities"
inbox.mkdir(parents=True)
history = [(3, 60, 205), (6, 60, 205), (9, 35, 240), (12, 75, 180), (15, 40, 210), (17, 45, 190)]
for i, (d, mins, w) in enumerate(history):
    tmp = root / f"h{i}.fit"
    make_fit(tmp, now - timedelta(days=d), minutes=mins, power=w)
    (inbox / f"{1000 + i}.fit.gz").write_bytes(gzip.compress(tmp.read_bytes()))
make_fit(inbox / "run.fit", now - timedelta(days=4, hours=10), minutes=30, power=0, manufacturer=1)


from m2g.ledger import Ledger  # noqa: E402


def a(gid, name, typ, start, dur, hr=None, dist=None, load=None):
    return {"id": gid, "name": name, "type": typ, "start": start, "duration_s": dur,
            "distance_m": dist, "avg_power": None, "avg_hr": hr, "training_load": load}


ACTS = [
    a("1", "Indoorfietsen", "indoor_cycling", now - timedelta(days=6, minutes=-2), 3550, 138, load=74),
    a("2", "Genk Lopen", "running", now - timedelta(days=4, hours=10), 1800, 151, 5600, load=41),
    a("3", "Zwemmen", "lap_swimming", now - timedelta(days=8, hours=9), 2100, None, 1800, load=22),
    a("4", "Indoorfietsen", "indoor_cycling", now - timedelta(days=12, minutes=-9), 4000, 131, load=58),
    # eerder geüpload: één met en één zonder trainingsbelasting
    a("5", "Fietsrit", "virtual_ride", now - timedelta(days=15), 2400, 140, 19200, load=None),
    a("6", "Fietsrit", "virtual_ride", now - timedelta(days=3), 3600, 140, 28800, load=63),
]


class Reader:
    name, label, official = "personal_api", "Garmin Personal API", True
    def connected(self): return True
    def list_activities(self, a_, b_): return ACTS


class DemoGarmin:
    reader = Reader()
    name, can_upload = "personal_api", True

    def connected(self):
        return True

    def list_activities(self, a_, b_):
        return ACTS

    def upload(self, p):
        from m2g import fitio
        s = fitio.summarize(fitio.read_fit(p))
        gid = f"u{len(ACTS)}"
        ACTS.append(a(gid, "Fietsrit", "virtual_ride", s["start"], s["duration_s"], 140, s["distance_m"]))
        return "uploaded", gid, None

    def status(self):
        return {"read": {"source": "personal_api", "label": "Garmin Personal API", "official": True, "connected": True},
                "upload": {"target": "garmin", "label": "Garmin-login", "error": None},
                "has_personal_key": True, "has_csv": False}


L = Ledger()
L.set((now - timedelta(days=15)).strftime("%Y-%m-%dT%H:%M:%SZ"), "uploaded", "demo", "5")
L.set((now - timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ"), "uploaded", "demo", "6")
L.set((now - timedelta(days=9)).strftime("%Y-%m-%dT%H:%M:%SZ"), "uploaded", "demo", "x9")
garmin.make_backend = lambda prefer="auto", uploader=None: DemoGarmin()
port = int(os.environ.get("PORT", 8787))
server.serve(port=port, open_browser=False)
