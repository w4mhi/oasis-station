"""The Bluetooth plugin: its page appears in the navigation only while it is
installed, and its routes forward to oasis-state and speak its refusals."""
import pytest

from oasis.common import db, features, layout
from oasis.server.app import create_app
from oasis.state import client

H = {"X-OASIS-Request": "1"}


@pytest.fixture
def installed(monkeypatch):
    monkeypatch.setattr(features, "installed_now", lambda: {"bluetooth"})


def test_its_files_are_served_only_while_installed(monkeypatch):
    c = create_app().test_client()
    monkeypatch.setattr(features, "installed_now", lambda: set())
    assert c.get("/plugins/bluetooth/setup.js").status_code == 404
    assert not layout._page_exists("/plugins/bluetooth/setup.html")
    monkeypatch.setattr(features, "installed_now", lambda: {"bluetooth"})
    for name in ("setup.html", "setup.js", "setup.css"):
        assert c.get(f"/plugins/bluetooth/{name}").status_code == 200, name
    assert layout._page_exists("/plugins/bluetooth/setup.html")
    assert not layout._page_exists("/plugins/no_such_plugin/setup.html")


def test_setup_offers_its_section_once_installed(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    conn = db.connect(tmp_path / "state.db")
    db.seed_station_defaults(conn)
    c = create_app().test_client()
    rows = {r["id"]: r for r in c.get("/api/setup/features").get_json()["features"]}
    assert rows["bluetooth"]["setup"] is None and rows["pluto"]["setup"] is None
    db.record_installed(conn, "bluetooth", "2.17.1")
    db.record_installed(conn, "pluto", "2.17.1")
    conn.close()
    rows = {r["id"]: r for r in c.get("/api/setup/features").get_json()["features"]}
    assert rows["bluetooth"]["setup"] == "/plugins/bluetooth/setup"
    assert rows["pluto"]["setup"] is None                   # nothing to set up on a page


def test_a_call_is_forwarded(installed, monkeypatch):
    calls = []
    monkeypatch.setattr(client, "call", lambda name, args=None, **kw: calls.append((name, args)) or {"started": "pair"})
    r = create_app().test_client().post("/api/bluetooth/pair", json={"mac": "90:CE:B8:D7:A4:EB"}, headers=H)
    assert r.status_code == 200 and r.get_json()["result"] == {"started": "pair"}
    assert calls == [("bluetooth.pair", {"mac": "90:CE:B8:D7:A4:EB"})]


def test_refusals_and_a_missing_state_service_read_as_text(installed, monkeypatch):
    def refuse(name, args=None, **kw):
        raise client.StateRefused("bluetooth.busy", what_text="bluetooth.busy.scan")
    monkeypatch.setattr(client, "call", refuse)
    c = create_app().test_client()
    body = c.post("/api/bluetooth/pair", json={}, headers=H).get_json()
    assert body["code"] == "bluetooth.busy" and "a scan" in body["error"]

    def down(name, args=None, **kw):
        raise client.StateUnavailable("no")
    monkeypatch.setattr(client, "call", down)
    r = c.post("/api/bluetooth/scan", json={}, headers=H)
    assert r.status_code == 503 and r.get_json()["code"] == "state.unavailable"
    assert c.post("/api/bluetooth/format", json={}, headers=H).status_code == 404


def test_not_installed_means_no_api(monkeypatch):
    monkeypatch.setattr(features, "installed_now", lambda: set())
    r = create_app().test_client().post("/api/bluetooth/scan", json={}, headers=H)
    assert r.status_code == 404
