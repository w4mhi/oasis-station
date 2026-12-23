"""STATION's API: the catalogue, and connect / drop / start-stop forwarded to
oasis-state (stubbed here)."""
import pytest

from oasis.server.app import create_app
from oasis.state import client as state_client

H = {"X-OASIS-Request": "1"}
ROWS = [{"id": "draws-audio", "kind": "draws-audio", "assignments": {"right": ["winlink"]}},
        {"id": "rtl-sdr-1", "kind": "rtl-sdr", "assignments": {}}]


@pytest.fixture
def calls(monkeypatch, tmp_path):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    seen = []

    def call(name, args=None, **kw):
        seen.append((name, args))
        return ROWS if name == "devices" else {"done": name}
    monkeypatch.setattr(state_client, "call", call)
    return seen


def test_the_catalogue_names_every_kind_and_service():
    body = create_app().test_client().get("/api/hardware").get_json()
    assert body["families"][:3] == ["sdr", "tnc", "radio"]
    assert "rtl-sdr" in body["kinds"] and "detect" not in body["kinds"]["rtl-sdr"]
    assert body["services"][:5] == ["adsb", "nwr", "receiver", "cat", "satellites"]


def test_connect_alone_or_joining_what_the_port_carries(calls):
    c = create_app().test_client()
    c.post("/api/hardware/connect", json={"device": "draws-audio", "port": "left", "service": "winlink-gw"}, headers=H)
    assert calls[-1] == ("assign", {"device": "draws-audio", "port": "left", "route": ["winlink-gw"]})
    # The right radio carries Pat: the gateway joins it there.
    c.post("/api/hardware/connect", json={"device": "draws-audio", "port": "right", "service": "winlink-gw"}, headers=H)
    assert calls[-1] == ("assign", {"device": "draws-audio", "port": "right", "route": ["winlink", "winlink-gw"]})


def test_connect_refuses_a_route_the_port_does_not_offer(calls):
    c = create_app().test_client()
    r = c.post("/api/hardware/connect", json={"device": "rtl-sdr-1", "port": "rx", "service": "winlink"}, headers=H)
    assert r.status_code == 409 and r.get_json()["code"] == "hardware.no_such_route"


def test_drop_and_intent_are_forwarded(calls):
    c = create_app().test_client()
    assert c.post("/api/hardware/drop", json={"device": "rtl-sdr-1", "port": "rx"}, headers=H).status_code == 200
    assert c.post("/api/hardware/intent", json={"service": "adsb", "running": False}, headers=H).status_code == 200
    from oasis.common import texts
    assert calls[-2:] == [("unassign", {"device": "rtl-sdr-1", "port": "rx"}),
                          ("set_intent", {"service": "adsb", "running": False, "by": texts.render("access.by.station")})]
    assert c.post("/api/hardware/intent", json={"service": "adsb", "running": "no"}, headers=H).status_code == 400
    assert c.post("/api/hardware/drop", json={}, headers=H).status_code == 400


def test_a_change_needs_the_oasis_header(calls):
    r = create_app().test_client().post("/api/hardware/drop", json={"device": "x", "port": "rx"})
    assert r.status_code == 403


def test_a_devices_settings_are_forwarded(calls):
    c = create_app().test_client()
    r = c.post("/api/hardware/params", json={"device": "rtl-sdr-1", "params": {"gain": "38.6"}}, headers=H)
    assert r.status_code == 200 and calls[-1] == ("set_params", {"device": "rtl-sdr-1", "params": {"gain": "38.6"}})
    assert c.post("/api/hardware/params", json={"device": "rtl-sdr-1", "params": {}}, headers=H).status_code == 400
    assert c.post("/api/hardware/params", json={"device": "rtl-sdr-1", "params": "38"}, headers=H).status_code == 400


def test_start_and_stop_need_an_approved_device(calls):
    # STATION reads open; START/STOP from another screen needs it approved (2026-10-23).
    c = create_app().test_client()
    r = c.post("/api/hardware/intent", json={"service": "adsb", "running": True}, headers=H,
               environ_overrides={"REMOTE_ADDR": "192.0.2.7"})
    assert r.status_code == 403 and r.get_json()["code"] == "access.needs_device"
    assert c.get("/api/hardware", environ_overrides={"REMOTE_ADDR": "192.0.2.7"}).status_code == 200
