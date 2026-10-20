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
history = [(3, 45, 190), (6, 60, 205), (9, 35, 240), (12, 75, 180), (15, 40, 210)]
for i, (d, mins, w) in enumerate(history):
    tmp = root / f"h{i}.fit"
    make_fit(tmp, now - timedelta(days=d), minutes=mins, power=w)
    (inbox / f"{1000 + i}.fit.gz").write_bytes(gzip.compress(tmp.read_bytes()))
make_fit(inbox / "run.fit", now - timedelta(days=4, hours=10), minutes=30, power=0, manufacturer=1)


class DemoGarmin:
    name, can_upload = "garmin", True
    acts = [
        {"id": "1", "name": "Indoorfietsen", "type": "indoor_cycling", "start": now - timedelta(days=6) + timedelta(minutes=2),
         "duration_s": 3550, "distance_m": None, "avg_power": None, "avg_hr": 138},
        {"id": "2", "name": "Genk Lopen", "type": "running", "start": now - timedelta(days=4, hours=10),
         "duration_s": 1800, "distance_m": 5600, "avg_power": None, "avg_hr": 151},
        {"id": "3", "name": "Zwemmen", "type": "lap_swimming", "start": now - timedelta(days=8, hours=9),
         "duration_s": 2100, "distance_m": 1800, "avg_power": None, "avg_hr": None},
        {"id": "4", "name": "Indoorfietsen", "type": "indoor_cycling", "start": now - timedelta(days=12) + timedelta(minutes=9),
         "duration_s": 4000, "distance_m": None, "avg_power": None, "avg_hr": 131},
    ]

    def connected(self):
        return True

    def list_activities(self, a, b):
        return self.acts

    def upload(self, p):
        return "uploaded", "99", None


garmin.make_backend = lambda prefer="auto": DemoGarmin()
port = int(os.environ.get("PORT", 8787))
server.serve(port=port, open_browser=False)
