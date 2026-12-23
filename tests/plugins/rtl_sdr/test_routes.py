"""STATION's RENAME through the rtl_sdr plugin: the dongle's services held for
the write and released after, twins written with no hold, a hold that will
not come down writes nothing."""
import pytest

from oasis.plugins.rtl_sdr import rename, routes
from oasis.server.app import create_app
from oasis.state import client

H = {"X-OASIS-Request": "1"}
ROWS = [{"id": "rtl-sdr-00000001", "kind": "rtl-sdr", "identity": "00000001"}]


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    calls, down = [], {"now": True}

    def call(name, args=None, **kw):
        calls.append((name, args))
        if name == "devices":
            return ROWS
        if name == "device.hold":
            return {"services": ["adsb"], "down": down["now"]}
        if name == "rename_pending":
            return ROWS[0]["id"]
        raise client.StateRefused("state.unknown_call")
    monkeypatch.setattr(client, "call", call)
    monkeypatch.setattr("oasis.common.features.installed_now", lambda: {"rtl_sdr"})
    monkeypatch.setattr(routes.time, "sleep", lambda s: None)
    c = create_app().test_client()
    c.calls, c.down = calls, down
    return c


def ports(monkeypatch, twins=0):
    monkeypatch.setattr(rename, "rtl_ports", lambda root=rename.USB: [{"port": "1-1.2", "serial": "00000001", "twins": twins}])


def test_the_services_are_held_for_the_write_and_released_after(app, monkeypatch):
    ports(monkeypatch)
    written = []
    monkeypatch.setattr(rename, "run_helper", lambda port, serial: written.append(port) or (True, {"old": "00000001", "new": serial}))
    out = app.post("/api/rtl_sdr/rename", json={"port": "1-1.2", "serial": "ADSB1090"}, headers=H).get_json()
    assert out["ok"] and out["carried"] and out["held"] == ["adsb"] and written == ["1-1.2"]
    holds = [a["on"] for n, a in app.calls if n == "device.hold"]
    assert holds == [True, False]
    assert ("rename_pending", {"kind": "rtl-sdr", "from": "00000001", "to": "ADSB1090"}) in app.calls


def test_twins_are_written_with_no_hold_and_nothing_carried(app, monkeypatch):
    ports(monkeypatch, twins=1)
    monkeypatch.setattr(rename, "run_helper", lambda port, serial: (True, {"old": "00000001", "new": serial}))
    out = app.post("/api/rtl_sdr/rename", json={"port": "1-1.2", "serial": "NEW1"}, headers=H).get_json()
    assert out["carried"] is False and not any(n in ("device.hold", "rename_pending") for n, _ in app.calls)


def test_a_hold_that_will_not_come_down_writes_nothing(app, monkeypatch):
    ports(monkeypatch)
    app.down["now"] = False
    clock = iter(range(0, 1000, 5))
    monkeypatch.setattr(routes.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(rename, "run_helper", lambda *a: pytest.fail("written while running"))
    out = app.post("/api/rtl_sdr/rename", json={"port": "1-1.2", "serial": "NEW1"}, headers=H)
    assert out.status_code == 409 and out.get_json()["code"] == "rtl_sdr.rename.not_stopped"
    assert [a["on"] for n, a in app.calls if n == "device.hold"][-1] is False


def test_refusals_in_words(app, monkeypatch):
    ports(monkeypatch)
    assert app.post("/api/rtl_sdr/rename", json={"port": "x;y", "serial": "A"}, headers=H).get_json()["code"] == "rtl_sdr.rename.bad_port"
    assert app.post("/api/rtl_sdr/rename", json={"port": "1-1.2", "serial": "a b"}, headers=H).get_json()["code"] == "rtl_sdr.rename.bad_serial"
    assert app.post("/api/rtl_sdr/rename", json={"port": "1-1.9", "serial": "A1"}, headers=H).get_json()["code"] == "rtl_sdr.rename.not_rtl"
    monkeypatch.setattr(rename, "run_helper", lambda port, serial: (False, "rtl_sdr.rename.busy"))
    out = app.post("/api/rtl_sdr/rename", json={"port": "1-1.2", "serial": "A1"}, headers=H)
    assert out.get_json()["code"] == "rtl_sdr.rename.busy" and [a["on"] for n, a in app.calls if n == "device.hold"][-1] is False
