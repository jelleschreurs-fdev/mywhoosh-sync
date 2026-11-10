"""Inventaris voor de coach: geen Garmin-waarden in het rapport, wel een bruikbare CP-schatting."""
import importlib
from datetime import date, datetime, timezone

import pytest

from make_fit import make_fit


@pytest.fixture
def probe(tmp_path, monkeypatch):
    monkeypatch.setenv("M2G_HOME", str(tmp_path / "home"))
    from m2g import paths
    importlib.reload(paths)
    from m2g import probe as p
    return importlib.reload(p)


def test_best_powers_and_cp_from_a_known_curve(probe):
    cp, wp = 250, 20000                       # P = W'/t + CP
    best = {t: round(wp / t + cp) for t in probe.CP_DURATIONS}
    est = probe.estimate_cp(best)
    assert abs(est["cp"] - cp) <= 2 and abs(est["w_prime_kj"] - 20) <= 0.5
    watts = [100] * 600 + [300] * 200 + [100] * 600
    got = probe.best_powers(watts, (180, 420, 3600))
    assert got[180] == 300 and got[3600] is None


def test_cp_needs_three_long_efforts(probe):
    assert probe.estimate_cp({60: 400, 180: 320, 420: None, 720: None}) is None


class FakeReader:
    def __init__(self):
        self.calls = []

    def _raw(self, path, params=None):
        self.calls.append(path)
        if "trainingreadiness" in path:
            raise RuntimeError("404")
        if "activities/search" in path:
            return [{"activityId": 1, "directWorkoutRpe": 50, "secret": "x"}, {"activityId": 2}]
        if path.startswith("/activity-service/activity/"):
            return {"summaryDTO": {"directWorkoutFeel": None}}
        return {"score": 73, "nested": {"value": 12}}


def test_garmin_checks_keep_keys_not_values(probe):
    out = probe.garmin_checks(FakeReader(), date(2026, 11, 10))
    by = {c["name"]: c for c in out}
    assert by["Trainingsgereedheid"]["ok"] is False and "404" in by["Trainingsgereedheid"]["error"]
    assert by["Trainingsstatus"]["keys"] == ["score", "nested", "nested.value"]
    assert "73" not in str(by["Trainingsstatus"])               # geen waarden
    feel = by["Gevoel per activiteit"]
    assert feel["with_feel"] == 1 and feel["items"] == 2


def test_run_writes_report_with_rides(probe, tmp_path):
    f = tmp_path / "rit.fit"
    start = datetime(2026, 11, 1, 18, 0, tzinfo=timezone.utc)
    make_fit(f, start, minutes=25, power=220)
    rides = [{"start": start, "path": str(f)}]
    rep = probe.run(backend=None, rides=rides, today=date(2026, 11, 10))
    assert rep["rides"]["rides"] == 1 and rep["rides"]["with_power"] == 1
    assert rep["rides"]["best_w"]["20 min"] >= 215
    assert probe.REPORT.exists() and "Garmin niet gekoppeld" in probe.text(rep)


def test_both_garmin_sources_are_checked(probe):
    class Up:
        api = None
        def connected(self):
            return True
    class Personal(FakeReader):
        name = "personal_api"
    class B:
        reader, uploader = Personal(), Up()
        def connected(self):
            return True
    readers = probe._readers(B())
    assert [r.name for r in readers] == ["personal_api", "garmin_login"]
