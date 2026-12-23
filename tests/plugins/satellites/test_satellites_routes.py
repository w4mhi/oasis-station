"""The satellites plugin's routes in oasis-web (plugins/satellites/routes.py)."""
import pytest

from oasis.common import features, jobs
from oasis.plugins.satellites import roster
from oasis.server.app import OASIS_REQUEST_HEADER, create_app

WRITE = {OASIS_REQUEST_HEADER: "1"}
AO7 = {"norad": 7530, "name": "OSCAR 7", "l1": "1 07530U 74089B   26278.26412103 -.00000040  00000+0  37435-4 0  9997",
       "l2": "2 07530 101.9911 292.6591 0011944 281.6714 141.1733 12.53699853374310"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(features, "installed_now", lambda: {"satellites"})
    return create_app().test_client()


def test_a_saved_monitored_list_is_published_for_the_kiosk(client, monkeypatch):
    # .28, 2026-10-24: satellites ticked on the page reached the kiosk's card only at its 10-minute read.
    from oasis.plugins.satellites import routes
    sent = []
    monkeypatch.setattr(routes.client, "publish", lambda topic, data, **_: sent.append((topic, data)) or True)
    assert client.put("/api/satellites/settings", json={"monitored": [25544, 7530]}, headers=WRITE).status_code == 200
    assert sent == [("satellites.settings", {"monitored": [7530, 25544]})]   # as saved: sorted


def test_settings_are_read_changed_and_refused_when_wrong(client):
    assert client.get("/api/satellites/settings").get_json() == {"ok": True, "monitored": [], "min_elev": 10.0,
                                                                 "use_mask": True, "decode_after": "hand"}
    r = client.put("/api/satellites/settings", json={"monitored": [7530]}, headers=WRITE)
    assert r.status_code == 200 and r.get_json()["monitored"] == [7530]
    r = client.put("/api/satellites/settings", json={"min_elev": 20}, headers=WRITE)
    assert r.get_json() == {"ok": True, "monitored": [7530], "min_elev": 20.0, "use_mask": True, "decode_after": "hand"}   # the others kept
    r = client.put("/api/satellites/settings", json={"decode_after": "auto"}, headers=WRITE)
    assert r.get_json()["decode_after"] == "auto" and r.get_json()["min_elev"] == 20.0
    r = client.put("/api/satellites/settings", json={"use_mask": False}, headers=WRITE)
    assert r.get_json()["use_mask"] is False and r.get_json()["decode_after"] == "auto"
    r = client.put("/api/satellites/settings", json={"min_elev": 90}, headers=WRITE)
    assert r.status_code == 400 and r.get_json()["code"] == "satellites.bad_settings"
    assert client.put("/api/satellites/settings", json={"min_elev": 5}).status_code in (400, 403)   # no header: refused


def test_status_says_how_old_the_roster_is(client, tmp_path):
    assert client.get("/api/satellites/status").get_json()["present"] is False
    roster.save({"built_at": "2026-10-05T00:00:00Z", "count": 1, "satellites": [AO7]}, tmp_path / "satellites" / "roster.json")
    d = client.get("/api/satellites/status").get_json()
    assert d["present"] and d["count"] == 1 and d["tle_age_days"] > 0


def test_refresh_is_the_install_job_again(client, monkeypatch):
    seen = {}
    monkeypatch.setattr(jobs, "submit", lambda kind, payload: seen.update(kind=kind, **payload) or "j1")
    assert client.post("/api/satellites/refresh", json={}, headers=WRITE).get_json() == {"ok": True, "job": "j1"}
    assert seen["kind"] == "install_feature" and seen["feature"] == "satellites" and seen["refresh"] is True


def test_the_world_map_is_natural_earths_countries(client):
    r = client.get("/api/satellites/world")
    doc = r.get_json()
    assert r.status_code == 200 and doc["source"].startswith("Natural Earth 110m") and len(doc["polys"]) > 250
    assert all(-180 <= lon <= 180 and -90 <= lat <= 90 for ring in doc["polys"] for lon, lat in ring)


def test_the_horizon_mask_needs_a_position_and_says_how_its_build_goes(client, tmp_path):
    d = client.get("/api/satellites/horizon").get_json()
    assert d["ok"] and d["horizon"] is None and d["stale"] is False and d["job"]["state"] == "idle"
    r = client.post("/api/satellites/horizon", json={}, headers=WRITE)
    assert r.status_code == 400 and r.get_json()["code"] == "satellites.no_station"
