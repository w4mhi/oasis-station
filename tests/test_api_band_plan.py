"""/api/band-plan: the station's plan, from its country pack, for RADIO's strip
and the Lookup band-plan pages. Nothing loads or chooses another plan."""
import pytest

from oasis.common import db, features
from oasis.server.app import create_app

H = {"X-OASIS-Request": "1"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    db.connect(tmp_path / "state.db").close()
    monkeypatch.setattr(features, "installed_now", lambda: {"us"})
    return create_app().test_client()


def test_the_country_packs_plan_is_served(client):
    body = client.get("/api/band-plan").get_json()
    assert body["ok"] and body["plan"]["id"] == "us-fcc" and len(body["plan"]["entries"]) == 285


def test_a_station_with_no_plan_says_so(client, monkeypatch):
    monkeypatch.setattr(features, "installed_now", lambda: set())
    r = client.get("/api/band-plan")
    assert r.status_code == 404 and r.get_json()["code"] == "band_plan.none"


def test_nothing_loads_or_chooses_a_plan(client):
    for path in ("/api/band-plan/load", "/api/band-plan/select"):
        assert client.post(path, headers=H, json={}).status_code in (404, 405), path
    assert client.get("/api/band-plan/template").status_code == 404


def test_the_pages_are_served_and_under_lookup(client):
    for path in ("/static/tools/band-plan/", "/static/tools/band-plan/band.html", "/js/band-plan.js",
                 "/static/tools/band-plan/view.js", "/static/tools/band-plan/band-plan.css"):
        assert client.get(path).status_code == 200, path
    nav = client.get("/api/layout").get_json()["nav"]
    lookup = next(s for s in nav if s["key"] == "lookup")
    assert "/static/tools/band-plan/" in [i["href"] for i in lookup["items"]]
