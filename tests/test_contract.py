"""Public extension contract.

Ridebase (and any other extension) builds on these names. Changing or removing one is a
breaking change: bump the minor version (0.x) and note it in CHANGELOG.md.
See docs/adr/0001-separate-repos-with-hooks.md.
"""
import inspect

from m2g import cli, envfile, garmin, paths, plan, server


def test_server_hooks_exist():
    assert isinstance(server.EXTRA_GET, dict)
    assert isinstance(server.EXTRA_POST, dict)
    assert server.FRONTEND is None or callable(server.FRONTEND)
    assert isinstance(server.APP_NAME, str)
    assert hasattr(server.Handler, "_send")
    assert hasattr(server, "STATE")


def test_data_folder_and_plan():
    assert hasattr(paths, "HOME") and callable(paths.ensure_dirs)
    assert callable(plan.scan) and callable(plan.match) and callable(plan.ride_key)
    assert list(inspect.signature(plan.match).parameters) == ["rides", "garmin_acts"]


def test_garmin_read_api_for_gear():
    for name in ("bike_gear", "shoe_gear", "gear_activity_ids", "activity_weather", "activity_splits", "activity_details"):
        assert callable(getattr(garmin.GearApi, name))
    assert issubclass(garmin.PersonalApiReader, garmin.GearApi)
    assert issubclass(garmin.LoginReader, garmin.GearApi)
    assert callable(garmin.weather_from_json)


def test_cli_and_env():
    assert callable(cli.main) and callable(envfile.load)


def test_local_alias_follows_app_name_and_is_allowed(monkeypatch):
    from m2g import server
    monkeypatch.setattr(server, "APP_NAME", "Ridebase")
    monkeypatch.setattr(server, "ALLOWED_HOSTS", {"127.0.0.1"})
    assert server.local_alias() == "ridebase.localhost"
    assert "ridebase.localhost" in server.ALLOWED_HOSTS
    assert "ridebase.example.com" not in server.ALLOWED_HOSTS


def test_gear_list_splits_bikes_and_shoes():
    class Fake(garmin.GearApi):
        def _raw(self, path, params=None):
            return [{"uuid": "b1", "gearTypeName": "Bike", "displayName": "TT"},
                    {"uuid": "s1", "gearTypeName": "Shoes", "displayName": "Pegasus", "maximumMeters": 800000},
                    {"uuid": "x", "displayName": "Onbekend"}]
    f = Fake.__new__(Fake)
    assert [g["uuid"] for g in f.bike_gear()] == ["b1", "x"]
    assert f.shoe_gear() == [{"uuid": "s1", "status": None, "name": "Pegasus", "max_km": 800}]


def test_splits_and_extra_fields():
    class Fake(garmin.GearApi):
        def _raw(self, path, params=None):
            assert path.endswith("/123/splits")
            return {"lapDTOs": [{"distance": 1000, "duration": 330.5, "averageSpeed": 3.03, "averageHR": 148, "elevationGain": 4}]}
    s = Fake.__new__(Fake).activity_splits("123")
    assert s[0]["distance_m"] == 1000 and s[0]["avg_hr"] == 148 and s[0]["avg_power"] is None
    a = garmin.activity_from_json({"activityId": 1, "startTimeGMT": "2026-11-10 11:00:00", "averageSpeed": 2.8,
                                   "averageRunningCadenceInStepsPerMinute": 168, "avgStrideLength": 98.4, "elevationGain": 12})
    assert a["avg_speed"] == 2.8 and a["cadence"] == 168 and a["stride_m"] == .98 and a["elev_gain"] == 12


def test_details_downsampled():
    desc = [{"key": "sumElapsedDuration", "metricsIndex": 0}, {"key": "directHeartRate", "metricsIndex": 1},
            {"key": "directSpeed", "metricsIndex": 2}, {"key": "sumDistance", "metricsIndex": 3}, {"key": "directPower", "metricsIndex": 4}]
    rows = [{"metrics": [i, 140 + i % 2, 3.0 if i % 3 else None, i * 3.0, None]} for i in range(1000)]
    d = garmin.details_from_json({"metricDescriptors": desc, "activityDetailMetrics": rows}, points=100)
    assert len(d["t"]) == 100 and d["t"][0] == 9 and d["dist"][-1] == 2997.0
    assert d["hr"][0] == 140.5 and d["speed"][0] == 3.0 and "power" not in d and "alt" not in d
    assert garmin.details_from_json({}) is None and garmin.details_from_json(None) is None

    class Fake(garmin.GearApi):
        def _raw(self, path, params=None):
            assert path.endswith("/7/details") and params["maxChartSize"] == 2000
            return {"metricDescriptors": desc, "activityDetailMetrics": rows[:5]}
    assert Fake.__new__(Fake).activity_details("7")["t"] == [0, 1, 2, 3, 4]


def test_audit_chain_detects_tampering(tmp_path, monkeypatch):
    import importlib
    from m2g import audit
    monkeypatch.setattr(paths, "HOME", tmp_path)
    importlib.reload(audit)
    audit.record("start", app="x", version="1")
    audit.record("change", method="POST", path="/api/mark", status=200, hartslag=150, name="geheim")
    v = audit.verify()
    assert v["ok"] and v["count"] == 2
    text = (tmp_path / "audit.log").read_text()
    assert "hartslag" not in text and "geheim" not in text
    (tmp_path / "audit.log").write_text(text.replace("/api/mark", "/api/xxxx"))
    assert audit.verify() == {"ok": False, "count": 2, "broken_at": 2, "last": v["last"]}


def test_security_headers_and_size_limit():
    from m2g import server
    assert "frame-ancestors 'none'" in server.CSP and server.SECURITY_HEADERS["X-Content-Type-Options"] == "nosniff"
    assert server.MAX_BODY > 30 * 1024 * 1024
