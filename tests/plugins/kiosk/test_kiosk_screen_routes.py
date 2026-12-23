"""SCREEN's route in oasis-web (plugins/kiosk/routes.py): the user unit oasis-screen2."""
import subprocess
import sys

import pytest

from oasis.common import features
from oasis.plugins.kiosk import routes, screen2
from oasis.server.app import OASIS_REQUEST_HEADER, create_app

WRITE = {OASIS_REQUEST_HEADER: "1"}


@pytest.fixture
def station(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(features, "installed_now", lambda: {"kiosk"})
    s = {"active": False, "screens": ["HDMI-A-1", "HDMI-A-2"], "ran": [], "fail": False}

    def run(cmd, **kw):
        s["ran"].append(cmd)
        if cmd[:3] == ["systemctl", "--user", "is-active"]:
            return subprocess.CompletedProcess(cmd, 0 if s["active"] else 3, "", "")
        if cmd[0] == "systemd-run":
            s["active"] = not s["fail"]
            return subprocess.CompletedProcess(cmd, 1 if s["fail"] else 0, "", "")
        if cmd[:3] == ["systemctl", "--user", "stop"]:
            s["active"] = False
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(routes.subprocess, "run", run)
    monkeypatch.setattr(routes.screen2, "connected", lambda: s["screens"])
    s["client"] = create_app().test_client()
    return s


def test_present_with_two_screens_and_closed(station):
    assert station["client"].get("/api/kiosk/screen").get_json() == {"ok": True, "present": True, "open": False}
    station["screens"] = ["HDMI-A-1"]
    assert station["client"].get("/api/kiosk/screen").get_json()["present"] is False


def test_open_starts_the_user_unit_from_this_python(station):
    r = station["client"].post("/api/kiosk/screen", json={"open": True}, headers=WRITE)
    assert r.get_json() == {"ok": True, "open": True}
    start = next(c for c in station["ran"] if c[0] == "systemd-run")
    assert start[:4] == ["systemd-run", "--user", f"--unit={screen2.UNIT}", "--collect"]
    assert start[4:] == [sys.executable, "-m", "oasis.plugins.kiosk.screen2"]


def test_open_twice_starts_once(station):
    for _ in range(2):
        station["client"].post("/api/kiosk/screen", json={"open": True}, headers=WRITE)
    assert sum(1 for c in station["ran"] if c[0] == "systemd-run") == 1


def test_close_stops_it(station):
    station["active"] = True
    r = station["client"].post("/api/kiosk/screen", json={"open": False}, headers=WRITE)
    assert r.get_json() == {"ok": True, "open": False}
    assert ["systemctl", "--user", "stop", screen2.UNIT] in station["ran"]


def test_no_second_screen_is_refused(station):
    station["screens"] = ["HDMI-A-1"]
    r = station["client"].post("/api/kiosk/screen", json={"open": True}, headers=WRITE)
    assert r.status_code == 409 and r.get_json()["code"] == "kiosk.no_screen"


def test_a_unit_that_does_not_start_says_so(station):
    station["fail"] = True
    r = station["client"].post("/api/kiosk/screen", json={"open": True}, headers=WRITE)
    assert r.status_code == 500 and r.get_json()["code"] == "kiosk.screen_failed"


@pytest.mark.parametrize("body", [{}, {"open": "yes"}, {"open": 1}, []])
def test_a_wrong_body_is_refused(station, body):
    r = station["client"].post("/api/kiosk/screen", json=body, headers=WRITE)
    assert r.status_code == 400 and r.get_json()["code"] == "kiosk.bad_screen"
