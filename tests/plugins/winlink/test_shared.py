"""Winlink on the radio APRS has the rest of the time (an RT-950, Hybrid mode)."""
import json

import pytest

from oasis.common import db, devices
from oasis.plugins.winlink import config, shared
from tests.plugins.winlink.test_winlink import app, data  # noqa: F401

GO = "/api/connect?url=ax25%3A%2F%2F%2FN0CALL-10%3Ffreq%3D144920"


def ask(answer, asked):
    def said(command, timeout=None):
        asked.append(command)
        return answer
    return said


def test_a_connect_holds_aprs_first_and_goes_on():
    asked = []
    assert shared.ready(GO, 144920000, at=lambda: "hybrid", ask=ask("RPRT 0", asked)) is None
    assert asked == ["\\oasis_hold"]


@pytest.mark.parametrize("hz,answer,why", [
    (None, "RPRT 0", "error.winlink.needs_frequency"),            # it would call on the APRS channel
    (144921000, "RPRT 0", "error.winlink.out_of_reach"),          # not on 5 kHz
    (144920000, "RPRT -6", "error.winlink.radio_busy"),
    (144920000, None, "error.winlink.radio_busy")])
def test_why_a_connect_is_refused(hz, answer, why):
    assert shared.ready(GO, hz, at=lambda: "hybrid", ask=ask(answer, [])) == why


def test_telnet_and_every_other_radio_pass_unasked():
    asked = []
    assert shared.ready("/api/connect?url=telnet", None, at=lambda: "hybrid", ask=ask(None, asked)) is None
    assert shared.ready(GO, None, at=lambda: None, ask=ask(None, asked)) is None
    assert asked == []


def test_pat_tunes_an_rt950_through_the_links_own_rig(tmp_path):
    conn = db.connect(tmp_path / "state.db")
    cable = devices.seen(conn, "usb-serial", "3-2")
    devices.set_params(conn, cable, {"tnc": "ferrite"})
    devices.assign(conn, cable, "kiss", ["winlink", "aprs-kiss"])
    assert config.radio(conn) == ("ser", "usb-serial", 0)
    conn.close()
    assert config.shared_rig("usb-serial") == "127.0.0.1:4540" and config.shared_rig("digirig") is None


def test_the_dialog_locks_the_frequency_in_kiss_mode_only(app, data, monkeypatch):  # noqa: F811
    conn = db.connect(data / "state.db")
    cable = devices.seen(conn, "usb-serial", "3-2")
    devices.set_params(conn, cable, {"tnc": "ferrite"})
    devices.assign(conn, cable, "kiss", "winlink")
    conn.close()
    for mode, tunes in (("kiss", False), ("hybrid", True)):
        monkeypatch.setattr(shared.rig, "state", lambda mode=mode: {"mode": mode})
        assert app.get("/winlink/patui/dist/oasis/radio.json").get_json() == {"radio": True, "tunes": tunes, "shared": tunes}
        assert shared.lent() is tunes
    monkeypatch.setattr(shared.rig, "state", lambda: None)              # the link is not running
    assert shared.lent() is False


def test_radios_own_call_button_asks_the_same(app, data, monkeypatch):  # noqa: F811
    from oasis.plugins.winlink import routes
    monkeypatch.setattr(routes.recent, "read", lambda: [{"call": "N0CALL-10", "hz": None}])
    monkeypatch.setattr(routes, "_pat", lambda path: (200, json.dumps({"connected": False})))
    monkeypatch.setattr(shared, "lent", lambda: True)
    monkeypatch.setattr(routes.shared, "ready", lambda path, hz: "error.winlink.needs_frequency" if hz is None else None)
    dialled = []
    monkeypatch.setattr(routes.urllib.request, "urlopen", lambda *a, **k: dialled.append(a))
    rule = next(r.rule for r in app.application.url_map.iter_rules() if r.endpoint.endswith("call_station"))
    answer = app.post(rule, json={"call": "N0CALL-10", "hz": None}, headers={"X-OASIS-Request": "1"})
    assert (answer.status_code, answer.get_json()["code"]) == (409, "winlink.needs_frequency") and dialled == []


def test_a_connect_loses_only_its_frequency():
    assert shared.untuned("/api/connect?url=ax25%3A%2F%2F%2FN0CALL-10%3Ffreq%3D144920%26prehook%3Dx") == \
        "/api/connect?url=ax25%3A%2F%2F%2FN0CALL-10%3Fprehook%3Dx"
    assert shared.untuned("/api/connect?url=telnet%3A%2F%2Fcms") == "/api/connect?url=telnet%3A%2F%2Fcms"


@pytest.mark.parametrize("state", [
    {"mode": None, "cable": False}, {"mode": "asking", "cable": True}, None])          # pulled; just back; no link
def test_a_connect_with_no_radio_on_the_cable_is_refused(app, data, monkeypatch, state):  # noqa: F811
    # .46, 2026-12-23: the cable dropped off USB, and calls ran into "Dial timeout" as if nobody had answered.
    conn = db.connect(data / "state.db")
    cable = devices.seen(conn, "usb-serial", "3-2")
    devices.set_params(conn, cable, {"tnc": "ferrite"})
    devices.assign(conn, cable, "kiss", "winlink")
    conn.close()
    monkeypatch.setattr(shared.rig, "state", lambda: state)
    for hz in (144920000, None):
        assert shared.ready(GO, hz, ask=ask("RPRT 0", [])) == "error.winlink.no_cable"
    assert shared.ready("/api/connect?url=telnet", None, ask=ask(None, [])) is None
    monkeypatch.setattr(shared.rig, "state", lambda: {"mode": "kiss", "cable": True})
    assert shared.ready(GO, None, ask=ask(None, [])) is None
