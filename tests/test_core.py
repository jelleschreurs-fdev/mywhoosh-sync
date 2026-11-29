import gzip
import os
from datetime import date, datetime, timedelta, timezone

import pytest

UTC = timezone.utc


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("M2G_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("M2G_MYWHOOSH_DIR", str(tmp_path / "mw"))
    (tmp_path / "mw").mkdir()
    import importlib
    from m2g import paths, plan, ledger
    importlib.reload(paths)
    importlib.reload(ledger)
    importlib.reload(plan)
    paths.ensure_dirs()
    return tmp_path, paths, plan, ledger


class FakeGarmin:
    name, can_upload = "fake", True

    def __init__(self, acts=()):
        self.acts, self.uploads = list(acts), []

    def connected(self):
        return True

    def list_activities(self, a, b):
        return self.acts

    def upload(self, p):
        self.uploads.append(p)
        return "uploaded", str(len(self.uploads)), None


def act(gid, start, dur):
    return {"id": gid, "name": gid, "type": "cycling", "start": start, "duration_s": dur,
            "distance_m": None, "avg_power": None, "avg_hr": None}


def test_match_exact_overlap_and_none(env):
    _, _, plan, _ = env
    t = datetime(2026, 10, 1, 18, tzinfo=UTC)
    rides = [{"key": "a", "start": t, "duration_s": 3600},
             {"key": "b", "start": t + timedelta(days=1), "duration_s": 3600},
             {"key": "c", "start": t + timedelta(days=2), "duration_s": 3600}]
    g = [act("x", t + timedelta(seconds=60), 3600),
         act("y", t + timedelta(days=1, minutes=10), 3000),
         act("z", t + timedelta(days=2, hours=3), 3600)]
    m = plan.match(rides, g)
    assert m["a"] == ("x", "exact")
    assert m["b"] == ("y", "overlap")
    assert "c" not in m


def test_full_flow_no_duplicates(env):
    tmp, paths, plan, ledger = env
    from make_fit import make_fit
    t = datetime(2026, 10, 5, 18, tzinfo=UTC)
    make_fit(tmp / "mw" / "MyNewActivity-5.0.0.fit", t)
    raw = tmp / "old.fit"
    make_fit(raw, t - timedelta(days=2), minutes=40)
    (paths.INBOX / "old.fit.gz").write_bytes(gzip.compress(raw.read_bytes()))
    make_fit(paths.INBOX / "watch.fit", t - timedelta(days=1), manufacturer=1)

    g = FakeGarmin()
    L = ledger.Ledger()
    d0, d1 = date(2026, 10, 1), date(2026, 10, 10)
    p = plan.build_plan(d0, d1, g, L)
    states = {r["key"]: r["state"] for r in p["rows"]}
    assert sorted(states.values()) == ["garmin_device", "new", "new"]

    plan.execute({k for k, s in states.items() if s == "new"}, d0, d1, g, L, delay=0, verify_wait=0)
    assert len(g.uploads) == 2
    # opgeschoond bestand bevat nu avg_power
    from m2g import fitio
    assert not fitio.summarize(fitio.read_fit(g.uploads[0]))["avg_power_missing"]

    # tweede keer: niets meer te doen, ook niet als we het opnieuw vragen
    plan.execute(set(states), d0, d1, g, L, delay=0, verify_wait=0)
    assert len(g.uploads) == 2
    # MyWhoosh-rit staat in het archief (MyWhoosh overschrijft zijn bestand)
    assert len(list(paths.ARCHIVE.glob("*.fit"))) == 1


def test_existing_garmin_activity_blocks_upload(env):
    tmp, paths, plan, ledger = env
    from make_fit import make_fit
    t = datetime(2026, 10, 5, 18, tzinfo=UTC)
    make_fit(tmp / "mw" / "MyNewActivity-5.0.0.fit", t)
    g = FakeGarmin([act("w", t + timedelta(minutes=1), 1800)])
    L = ledger.Ledger()
    res = plan.execute({"2026-10-05T18:00:00Z"}, date(2026, 10, 1), date(2026, 10, 10), g, L, delay=0, verify_wait=0)
    assert res[0]["status"] == "in_garmin" and not g.uploads


def test_csv_backend(tmp_path, monkeypatch):
    monkeypatch.setenv("M2G_HOME", str(tmp_path))
    from m2g.garmin import CsvReader
    f = tmp_path / "a.csv"
    f.write_text('Activity Type,Date,Favorite,Title,Distance,Calories,Time\n'
                 'Virtual Cycling,2026-10-05 20:00:00,false,MyWhoosh,25.00,600,00:52:00\n', encoding="utf-8")
    acts = CsvReader(f).list_activities(date(2026, 10, 1), date(2026, 10, 10))
    assert len(acts) == 1 and acts[0]["duration_s"] == 3120 and acts[0]["distance_m"] == 25000


class EchoGarmin(FakeGarmin):
    """Na upload verschijnt de rit in Garmin, met of zonder trainingsbelasting."""

    def __init__(self, load):
        super().__init__()
        self.load = load

    def upload(self, p):
        from m2g import fitio
        s = fitio.summarize(fitio.read_fit(p))
        gid = f"g{len(self.uploads) + 1}"
        self.uploads.append(p)
        if self.load != "missing":
            a = act(gid, s["start"], s["duration_s"])
            a["training_load"] = self.load
            self.acts.append(a)
        return "uploaded", gid, None


@pytest.mark.parametrize("load,verify,state", [(62.0, "verified", "done"),
                                               (None, "no_load", "done"),
                                               ("missing", "pending", "unverified")])
def test_verification_after_upload(env, load, verify, state):
    tmp, paths, plan, ledger = env
    from make_fit import make_fit
    t = datetime(2026, 10, 5, 18, tzinfo=UTC)
    make_fit(tmp / "mw" / "MyNewActivity-5.0.0.fit", t)
    g = EchoGarmin(load)
    g.reader = type("R", (), {"name": "personal_api"})()
    L = ledger.Ledger()
    d0, d1 = date(2026, 10, 1), date(2026, 10, 10)
    res = plan.execute({"2026-10-05T18:00:00Z"}, d0, d1, g, L, delay=0, verify_wait=0)
    assert res[0]["verify"] == verify
    row = plan.build_plan(d0, d1, g, L)["rows"][0]
    assert row["state"] == state and row["verify"] == verify
    # nooit opnieuw uploaden, ook niet als hij nog niet bevestigd is
    plan.execute({"2026-10-05T18:00:00Z"}, d0, d1, g, L, delay=0, verify_wait=0)
    assert len(g.uploads) == 1


def test_personal_api_reader(tmp_path, monkeypatch):
    import importlib
    import io
    import json as _json
    monkeypatch.setenv("M2G_HOME", str(tmp_path))
    from m2g import paths, garmin
    importlib.reload(paths)
    importlib.reload(garmin)
    calls = []

    class Resp(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): pass

    page = [{"activityId": 1, "activityName": "MyWhoosh - Bruges", "startTimeGMT": "2026-10-20 18:19:58",
             "activityType": {"typeKey": "virtual_ride"}, "duration": 2100, "distance": 17872,
             "averageHR": 150, "avgPower": 210, "activityTrainingLoad": 61.4}]

    def opener(req, timeout=30):
        calls.append((req.get_method(), req.full_url, req.headers.get("Authorization")))
        if req.full_url.endswith("/token"):
            return Resp(b"tok123")
        return Resp(_json.dumps(page).encode())

    r = garmin.PersonalApiReader("k" * 32, opener=opener)
    acts = r.list_activities(date(2026, 10, 1), date(2026, 10, 25))
    assert acts[0]["training_load"] == 61.4 and acts[0]["start"].hour == 18
    assert calls[0][0] == "POST" and calls[0][2] == "ApiKey " + "k" * 32
    assert calls[1][2] == "Bearer tok123"
    # token wordt hergebruikt
    r.list_activities(date(2026, 10, 1), date(2026, 10, 25))
    assert sum(1 for c in calls if c[1].endswith("/token")) == 1


def test_personal_key_saved_privately(tmp_path, monkeypatch):
    import importlib
    import os
    import stat
    monkeypatch.setenv("M2G_HOME", str(tmp_path))
    monkeypatch.delenv("GARMIN_PERSONAL_API_KEY", raising=False)
    from m2g import paths, garmin
    importlib.reload(paths)
    importlib.reload(garmin)
    garmin.save_personal_key("abc" * 10)
    assert garmin.read_personal_key() == "abc" * 10
    if os.name == "posix":
        assert stat.S_IMODE(os.stat(garmin.ENV_FILE).st_mode) == 0o600


def test_clean_fit_device(tmp_path):
    from make_fit import make_fit
    from m2g import fitio
    from fit_tool.profile.messages.file_id_message import FileIdMessage
    from fit_tool.profile.messages.record_message import RecordMessage
    src, out = tmp_path / "a.fit", tmp_path / "b.fit"
    make_fit(src, datetime(2026, 10, 5, 18, tzinfo=UTC))
    fitio.clean_fit(fitio.read_fit(src), out, device="edge1040")
    f = fitio.read_fit(out)
    fid = next(r.message for r in f.records if isinstance(r.message, FileIdMessage))
    assert fid.manufacturer == 1 and fid.product == 3843
    rec = next(r.message for r in f.records if isinstance(r.message, RecordMessage))
    assert rec.temperature is None
    s = fitio.summarize(f)
    assert not s["avg_power_missing"] and s["start"] == datetime(2026, 10, 5, 18, tzinfo=UTC)
    with pytest.raises(ValueError):
        fitio.clean_fit(fitio.read_fit(src), out, device="fiets")


def test_envfile_loads_without_overriding(tmp_path, monkeypatch):
    from m2g import envfile
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("M2G_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("MYWHOOSH_EMAIL", "echt@omgeving.be")
    monkeypatch.delenv("MYWHOOSH_PASSWORD", raising=False)
    monkeypatch.delenv("M2G_DEVICE", raising=False)
    (tmp_path / ".env").write_text('MYWHOOSH_EMAIL=uit@env.be\nMYWHOOSH_PASSWORD="geheim # niet"\n# commentaar\nM2G_DEVICE=edge1040\nONBEKEND=x\n')
    used = envfile.load()
    import os
    assert used and os.environ["MYWHOOSH_EMAIL"] == "echt@omgeving.be"
    assert os.environ["MYWHOOSH_PASSWORD"] == "geheim # niet"
    assert os.environ["M2G_DEVICE"] == "edge1040" and "ONBEKEND" not in os.environ


def test_task_xml_is_valid():
    import xml.etree.ElementTree as ET
    from m2g import schedule
    x = schedule.task_xml(1)
    root = ET.fromstring(x.replace('encoding="UTF-16"', ""))
    ns = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
    assert root.find(".//t:CalendarTrigger/t:Repetition/t:Interval", ns).text == "PT60M"
    assert root.find(".//t:StartWhenAvailable", ns).text == "true"
    assert root.find(".//t:DisallowStartIfOnBatteries", ns).text == "false"
    assert "Power-Troubleshooter" in root.find(".//t:EventTrigger/t:Subscription", ns).text
    assert root.find(".//t:Arguments", ns).text == "-m m2g auto"


def test_real_mywhoosh_shape(tmp_path):
    """Bouw zoals de echte MyWhoosh-bestanden van oktober 2026."""
    from make_fit import make_fit
    from m2g import fitio
    from fit_tool.profile.messages.device_info_message import DeviceInfoMessage
    from fit_tool.profile.messages.record_message import RecordMessage
    from fit_tool.profile.messages.session_message import SessionMessage
    src, out = tmp_path / "mw.fit", tmp_path / "out.fit"
    make_fit(src, datetime(2026, 10, 26, 19, 30, tzinfo=UTC), minutes=20, power=230, mywhoosh=True)
    s = fitio.summarize(fitio.read_fit(src))
    assert s["virtual"] and s["manufacturer"] == 331 and s["np"] and s["max_power"]
    fitio.clean_fit(fitio.read_fit(src), out, device="edge1040")
    f = fitio.read_fit(out)
    dev = [r.message for r in f.records if isinstance(r.message, DeviceInfoMessage)]
    assert dev and dev[0].manufacturer == 1 and dev[0].product == 3843
    ses = next(r.message for r in f.records if isinstance(r.message, SessionMessage))
    assert fitio._enum(ses.sub_sport) in (58, "VIRTUAL_ACTIVITY")
    rec = [r.message for r in f.records if isinstance(r.message, RecordMessage)]
    assert rec[10].position_lat is not None and len(rec) == 20 * 60


def test_normalized_power():
    from m2g import fitio
    assert fitio.normalized_power([200] * 120) == 200
    assert fitio.normalized_power([100, 300] * 60) > 199  # wisselend vermogen
    assert fitio.normalized_power([200] * 10) is None


def test_background_cycle_found_and_silent(env):
    """Niets nieuw: lege samenvatting. Nieuwe rit in MyWhoosh: sleutel komt terug, staat in de lijst."""
    tmp, paths, plan, ledger = env
    import importlib
    from datetime import datetime, timedelta, timezone
    from m2g import mywhoosh_cloud, autorun
    importlib.reload(mywhoosh_cloud)
    importlib.reload(autorun)
    from make_fit import make_fit
    from test_mywhoosh_cloud import FakeMyWhoosh
    t = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(hours=2)
    src = tmp / "x.fit"
    make_fit(src, t, minutes=5, mywhoosh=True)
    fake = FakeMyWhoosh([], src.read_bytes())
    orig = mywhoosh_cloud.Client.__init__
    mywhoosh_cloud.Client.__init__ = lambda self, opener=None, manifest_url=None: orig(self, opener=fake, manifest_url=None)
    os.environ["MYWHOOSH_EMAIL"], os.environ["MYWHOOSH_PASSWORD"] = "a@b.be", "pw"
    try:
        assert autorun.cycle()["found"] == []           # stil als er niets is
        fake.items = [{"id": 9, "activityFileId": "f9", "date": t.isoformat()}]
        res = autorun.cycle()
        assert res["found"] == [plan.ride_key(t)] and res["error"] is None
        assert autorun.cycle()["found"] == []           # tweede keer niet opnieuw
    finally:
        mywhoosh_cloud.Client.__init__ = orig
        del os.environ["MYWHOOSH_EMAIL"], os.environ["MYWHOOSH_PASSWORD"]


def test_server_extension_hooks(env):
    """Ridebase en andere uitbreidingen hangen eigen routes en een eigen frontend aan de sync-server."""
    import importlib
    import json
    import threading
    import urllib.request
    from http.server import ThreadingHTTPServer
    from m2g import server
    importlib.reload(server)
    server.STATE = type("S", (), {"lock": threading.Lock()})()
    server.EXTRA_GET["/api/hallo"] = lambda h, q: h._send(200, {"hallo": q.get("naam", ["?"])[0]})
    server.EXTRA_POST["/api/echo"] = lambda h, b: h._send(200, b)
    server.FRONTEND = lambda path: (b"<h1>eigen</h1>", "text/html") if path == "/" else None
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        assert urllib.request.urlopen(base + "/").read() == b"<h1>eigen</h1>"
        assert json.loads(urllib.request.urlopen(base + "/api/hallo?naam=jan").read()) == {"hallo": "jan"}
        req = urllib.request.Request(base + "/api/echo", data=b'{"a": 1}', headers={"X-M2G": "1", "Content-Type": "application/json"})
        assert json.loads(urllib.request.urlopen(req).read()) == {"a": 1}
    finally:
        srv.shutdown()


def test_activity_keeps_power_curve_unless_excluded():
    from m2g.garmin import activity_from_json
    a = {"activityId": 1, "startTimeGMT": "2026-11-01 08:00:00", "maxAvgPower_300": 250, "maxAvgPower_1200": 220,
         "maxAvgPower_1": 900, "maxAvgPower_x": 5, "maxAvgPower_600": None}
    assert activity_from_json(a)["power_best"] == {300: 250, 1200: 220, 1: 900}
    assert activity_from_json({**a, "excludeFromPowerCurveReports": True})["power_best"] is None
    assert activity_from_json({"activityId": 2, "startTimeGMT": "2026-11-01 08:00:00"})["power_best"] is None


def test_streams_include_elevation_only_when_it_changes(tmp_path):
    from datetime import datetime, timezone
    from m2g import fitio
    from make_fit import make_fit
    f, g = tmp_path / "heuvel.fit", tmp_path / "vlak.fit"
    make_fit(f, datetime(2026, 11, 1, 8, tzinfo=timezone.utc), minutes=20, climb=True)
    make_fit(g, datetime(2026, 11, 1, 8, tzinfo=timezone.utc), minutes=20)
    s = fitio.streams(fitio.read_fit(f))
    assert len(s["alt"]) == len(s["t"]) and max(s["alt"]) - min(s["alt"]) > 40
    assert fitio.streams(fitio.read_fit(g))["alt"] == []
