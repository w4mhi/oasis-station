"""Core Wi-Fi (server/api_wifi.py): the scan floor (one scan per 20 s whatever
the number of callers, even at the same moment), the status it reads, and the
access point's name it shares with the fallback."""
import threading
import time

from oasis.server import api_wifi as routes


def test_callers_at_the_same_moment_share_one_scan(monkeypatch):
    calls = []

    def slow_scan(*sub, **kw):
        calls.append(sub)
        time.sleep(0.2)                                    # a scan takes a while
        return True, "SSID", ""
    monkeypatch.setattr(routes, "_netctl", slow_scan)
    monkeypatch.setitem(routes._scan_last, "at", 0.0)
    monkeypatch.setitem(routes._scan_last, "outcome", None)
    out = []
    threads = [threading.Thread(target=lambda: out.append(routes._scan_once())) for _ in range(4)]
    for th in threads:
        th.start()
    for th in threads:
        th.join(5)
    assert len(calls) == 1
    assert sorted(o[-1] for o in out) == [False, True, True, True]   # one fresh, three cached
    assert all(o[:2] == (True, "SSID") for o in out)


def test_status_names_the_access_point_the_fallback_creates():
    from oasis.plugins.ap_fallback import install
    assert routes.AP_CON == install.AP_CON
    assert (routes.AP_SSID, routes.AP_PSK) == (install.DEFAULT_SSID, install.DEFAULT_PSK)
    assert routes.parse_status("OASIS-AP:802-11-wireless:wlan0\n") == ("ap", "OASIS-AP", "wlan0")
    assert routes.parse_status("netplan-wlan-Home:802-11-wireless:wlan0\n") == ("client", "netplan-wlan-Home", "wlan0")
    assert routes.parse_status("") == ("none", None, None)


def test_wifi_is_core_and_answers_without_the_fallback(tmp_path, monkeypatch):
    from oasis.common import db
    from oasis.server.app import create_app
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    db.seed_station_defaults(db.connect(tmp_path / "state.db"))
    body = create_app().test_client().get("/api/wifi/status").get_json()
    assert body["ok"] and body["fallback"] is False and body["supported"] is False
    assert body["ap_ssid"] == "OASIS" and body["hostname"]            # Setup's OFFLINE ACCESS names them


def test_the_helper_finds_its_device_and_installs_with_core():
    from oasis.common import paths, privileges
    spec = privileges.declared()["helpers"]["netctl"]
    text = (paths.package_files() / spec["source"]).read_text()
    assert "__IFACE__" not in text and "__AP_CON__" not in text and 'AP_CON="OASIS-AP"' in text
