"""Nagebootste MyWhoosh-API: endpoints die breken, velden die verschuiven, kapotte downloads."""
import importlib
import io
import json
import urllib.error
from datetime import datetime, timedelta, timezone

import pytest

UTC = timezone.utc


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass


class FakeMyWhoosh:
    def __init__(self, items, fit_bytes, dead=(), routes=None):
        self.items, self.fit, self.dead = items, fit_bytes, set(dead)
        self.calls = []
        self.routes = routes or {
            "https://services.mywhoosh.com/http-service/api/login": "login",
            "https://service14.mywhoosh.com/v2/rider/profile/activities": "list",
            "https://service14.mywhoosh.com/v2/rider/profile/download-activity-file": "download",
        }
        self.manifest = None

    def __call__(self, req, timeout=30):
        url = req.full_url
        self.calls.append(url)
        if url in self.dead:
            raise urllib.error.HTTPError(url, 404, "gone", {}, None)
        if url == "https://example.test/endpoints.json":
            return Resp(json.dumps(self.manifest).encode())
        if url == "https://s3.test/ride.fit":
            return Resp(self.fit)
        kind = self.routes.get(url)
        body = json.loads(req.data or b"{}")
        if kind == "login":
            return Resp(json.dumps({"Success": True, "AccessToken": "tok", "WhooshId": "w1"}).encode())
        if kind == "list":
            page = body.get("page", 1)
            return Resp(json.dumps({"data": {"results": self.items if page == 1 else []}}).encode())
        if kind == "download":
            return Resp(json.dumps({"data": "https://s3.test/ride.fit"}).encode())
        raise urllib.error.HTTPError(url, 404, "unknown", {}, None)


@pytest.fixture
def mc(tmp_path, monkeypatch):
    monkeypatch.setenv("M2G_HOME", str(tmp_path))
    monkeypatch.setenv("MYWHOOSH_EMAIL", "a@b.be")
    monkeypatch.setenv("MYWHOOSH_PASSWORD", "pw")
    monkeypatch.delenv("M2G_ENDPOINTS_URL", raising=False)
    from m2g import paths, mywhoosh_cloud
    importlib.reload(paths)
    return importlib.reload(mywhoosh_cloud)


def fit_bytes(tmp_path, start):
    from make_fit import make_fit
    p = tmp_path / "src.fit"
    make_fit(p, start, minutes=5)
    return p.read_bytes()


def test_date_field_is_learned_and_tried_first(mc, tmp_path):
    t = datetime.now(UTC).replace(microsecond=0) - timedelta(days=1)
    items = [{"id": 1, "activityFileId": "f1", "startTime": t.isoformat()}]
    fake = FakeMyWhoosh(items, fit_bytes(tmp_path, t))
    c = mc.Client(opener=fake)
    c.login()
    acts = c.activities(t - timedelta(days=2))
    assert acts[0]["start"] == t
    assert mc.status()["date_field"] == "startTime"
    # nieuw antwoord: 'date' bevat rommel, 'startTime' blijft juist -> startTime wint want onthouden
    fake.items = [{"id": 2, "activityFileId": "f2", "date": "onbekend", "startTime": t.isoformat()}]
    c2 = mc.Client(opener=fake)
    c2.login()
    assert c2.activities(t - timedelta(days=2))[0]["start"] == t
    assert c2.ad.order("field_date", mc.FIELDS["date"])[0] == "startTime"


def test_implausible_date_is_skipped(mc, tmp_path):
    t = datetime.now(UTC).replace(microsecond=0) - timedelta(hours=3)
    items = [{"id": 1, "activityFileId": "f1", "date": "1970-01-01T00:00:00Z", "createdAt": int(t.timestamp() * 1000)}]
    c = mc.Client(opener=FakeMyWhoosh(items, b""))
    c.login()
    assert c.activities(t - timedelta(days=1))[0]["start"] == t
    assert mc.status()["date_field"] == "createdAt"


def test_endpoint_fallback_and_memory(mc, tmp_path):
    t = datetime.now(UTC).replace(microsecond=0) - timedelta(days=1)
    broken = "https://service99.mywhoosh.com/v3/activities"
    mc.ENDPOINTS_FILE.write_text(json.dumps({"list": [broken]}))
    fake = FakeMyWhoosh([{"id": 1, "activityFileId": "f", "date": t.isoformat()}], b"", dead=[broken])
    c = mc.Client(opener=fake)
    c.login()
    c.activities(t - timedelta(days=2))
    assert mc.status()["endpoints"]["list"] == "https://service14.mywhoosh.com/v2/rider/profile/activities"
    fake.calls.clear()
    c2 = mc.Client(opener=fake)
    c2.login()
    c2.activities(t - timedelta(days=2))
    assert broken not in fake.calls  # werkende versie wordt eerst geprobeerd


def test_manifest_heals_broken_api(mc, tmp_path, monkeypatch):
    t = datetime.now(UTC).replace(microsecond=0) - timedelta(days=1)
    new_list = "https://service20.mywhoosh.com/v3/rider/activities"
    old_list = "https://service14.mywhoosh.com/v2/rider/profile/activities"
    fake = FakeMyWhoosh([{"id": 1, "activityFileId": "f", "date": t.isoformat()}], b"", dead=[old_list])
    fake.routes[new_list] = "list"
    fake.manifest = {"list": [new_list]}
    c = mc.Client(opener=fake, manifest_url="https://example.test/endpoints.json")
    c.login()
    assert c.activities(t - timedelta(days=2))
    assert mc.status()["endpoints"]["list"] == new_list
    assert mc.status()["last_failure"] is None


def test_everything_broken_gives_clear_error(mc, tmp_path):
    old_list = "https://service14.mywhoosh.com/v2/rider/profile/activities"
    c = mc.Client(opener=FakeMyWhoosh([], b"", dead=[old_list]))
    c.login()
    with pytest.raises(mc.MyWhooshError) as e:
        c.activities(datetime.now(UTC) - timedelta(days=2))
    assert e.value.step == "list"
    assert "oplijsten" in mc.status()["last_failure"]["message"]


def test_fetch_new_downloads_only_unknown_and_valid(mc, tmp_path):
    t1 = datetime.now(UTC).replace(microsecond=0) - timedelta(days=2)
    t2 = datetime.now(UTC).replace(microsecond=0) - timedelta(days=1)
    items = [{"id": 1, "activityFileId": "f1", "date": t1.isoformat()},
             {"id": 2, "activityFileId": "f2", "date": t2.isoformat()}]
    fake = FakeMyWhoosh(items, fit_bytes(tmp_path, t2))
    new = mc.fetch_new(t1 - timedelta(days=1), [t1 + timedelta(seconds=30)], client=mc.Client(opener=fake))
    assert len(new) == 1 and new[0].read_bytes()[8:12] == b".FIT"
    # kapotte download wordt geweigerd
    fake.fit = b"<html>error</html>"
    for f in mc.CLOUD_DIR.glob("*.fit"):
        f.unlink()
    assert mc.fetch_new(t1 - timedelta(days=1), [t1], client=mc.Client(opener=fake)) == []
    assert mc.status()["last_failure"]["step"] == "download"
