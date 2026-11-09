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
    for name in ("bike_gear", "gear_activity_ids", "activity_weather"):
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
