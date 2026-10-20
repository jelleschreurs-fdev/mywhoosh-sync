import gzip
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
    importlib.reload(paths); importlib.reload(ledger); importlib.reload(plan)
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

    plan.execute({k for k, s in states.items() if s == "new"}, d0, d1, g, L, delay=0)
    assert len(g.uploads) == 2
    # opgeschoond bestand bevat nu avg_power
    from m2g import fitio
    assert not fitio.summarize(fitio.read_fit(g.uploads[0]))["avg_power_missing"]

    # tweede keer: niets meer te doen, ook niet als we het opnieuw vragen
    plan.execute(set(states), d0, d1, g, L, delay=0)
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
    res = plan.execute({"2026-10-05T18:00:00Z"}, date(2026, 10, 1), date(2026, 10, 10), g, L, delay=0)
    assert res[0]["status"] == "in_garmin" and not g.uploads


def test_csv_backend(tmp_path, monkeypatch):
    monkeypatch.setenv("M2G_HOME", str(tmp_path))
    from m2g.garmin import CsvBackend
    f = tmp_path / "a.csv"
    f.write_text('Activity Type,Date,Favorite,Title,Distance,Calories,Time\n'
                 'Virtual Cycling,2026-10-05 20:00:00,false,MyWhoosh,25.00,600,00:52:00\n', encoding="utf-8")
    acts = CsvBackend(f).list_activities(date(2026, 10, 1), date(2026, 10, 10))
    assert len(acts) == 1 and acts[0]["duration_s"] == 3120 and acts[0]["distance_m"] == 25000
