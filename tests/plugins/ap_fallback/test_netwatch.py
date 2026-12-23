"""oasis-netwatch: listens to NetworkManager (nmcli monitor) instead of polling
it, and its decision (when to raise the AP, when to look again) is the same
as before: a 45 s grace after the client link goes."""
import importlib.machinery
import importlib.util
from pathlib import Path

PATH = Path(__file__).resolve().parents[3] / "src" / "oasis" / "plugins" / "ap_fallback" / "oasis-netwatch"
loader = importlib.machinery.SourceFileLoader("oasis_netwatch", str(PATH))
netwatch = importlib.util.module_from_spec(importlib.util.spec_from_loader("oasis_netwatch", loader))
loader.exec_module(netwatch)


def test_the_ap_comes_up_only_after_the_grace_and_a_return_cancels_it():
    w = netwatch.Watch(grace=45, safety=300)
    assert w.wait(0) == 300                                  # healthy: only the safety look
    assert w.look(0, client=True, ap=False) is False
    assert w.look(10, client=False, ap=False) is False       # lost: the grace starts
    assert w.wait(10) == 45                                  # the deadline, not a poll
    assert w.look(40, client=False, ap=False) is False
    assert w.wait(40) == 15
    assert w.look(30.5 + 25, client=False, ap=False) is True  # 45.5 s down: raise the AP
    w2 = netwatch.Watch(grace=45)
    w2.look(0, client=False, ap=False)
    assert w2.look(20, client=True, ap=False) is False and w2.down_since is None   # back: cancelled


def test_serving_the_ap_is_not_a_loss():
    w = netwatch.Watch(grace=45)
    assert w.look(0, client=False, ap=True) is False and w.down_since is None


def test_it_listens_and_does_not_poll():
    text = PATH.read_text()
    assert '["nmcli", "monitor"]' in text
    assert "POLL" not in text and "time.sleep(POLL)" not in text


def test_it_says_the_wifi_state_to_oasis_state_and_again_after_a_reconnect(monkeypatch):
    import json
    import shutil
    import socket
    import tempfile
    short = tempfile.mkdtemp(prefix="oasis-", dir="/tmp")   # AF_UNIX paths are ~100 bytes at most
    path = f"{short}/s.sock"
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(path)
    srv.listen(2)
    bus = netwatch.Bus(path)
    monkeypatch.setattr(netwatch, "client_ssid", lambda: "HomeNet")
    monkeypatch.setattr(netwatch, "client_ip", lambda: "192.168.4.20")
    assert bus.publish(netwatch.wifi(client=True, ap=False))
    conn, _ = srv.accept()
    f0 = conn.makefile()
    lines = [json.loads(f0.readline()), json.loads(f0.readline())]
    assert lines[0] == {"hello": "oasis-netwatch"}
    assert lines[1] == {"publish": "ap_fallback.wifi",
                        "data": {"supported": True, "mode": "client", "ssid": "HomeNet", "ap_ip": "10.42.0.1",
                                 "ip": "192.168.4.20"}}
    conn.shutdown(socket.SHUT_RDWR)                         # oasis-state went away (makefile keeps the fd)
    f0.close()
    conn.close()
    bus.readable()
    assert bus.sock is None
    assert bus.connect()                                    # it came back: the last state, said again
    conn2, _ = srv.accept()
    f = conn2.makefile()
    assert json.loads(f.readline()) == {"hello": "oasis-netwatch"}
    assert json.loads(f.readline())["data"]["mode"] == "client"
    f.close()
    conn2.close()
    bus.drop()
    srv.close()
    shutil.rmtree(short, ignore_errors=True)


def test_the_states_it_says():
    ap = netwatch.wifi(client=False, ap=True)
    assert (ap["mode"], ap["ip"]) == ("ap", "10.42.0.1")              # hosting the AP: its own address
    assert netwatch.wifi(client=False, ap=False) == {"supported": True, "mode": "none", "ssid": None,
                                                     "ap_ip": "10.42.0.1", "ip": None}


def test_the_address_is_the_wifi_interfaces_first(monkeypatch):
    """The kiosk shows the station's address (the maintainer, 2026-10-24: the Wi-Fi's)."""
    from types import SimpleNamespace as R
    out = {"text": "192.168.4.20/24\n"}
    monkeypatch.setattr(netwatch, "nm", lambda *a, **k: R(returncode=0, stdout=out["text"]))
    assert netwatch.client_ip() == "192.168.4.20"
    out["text"] = "192.168.4.20/24 | 10.0.0.5/8\n"
    assert netwatch.client_ip() == "192.168.4.20"
    out["text"] = "\n"
    assert netwatch.client_ip() is None
    monkeypatch.setattr(netwatch, "nm", lambda *a, **k: None)
    assert netwatch.client_ip() is None


def test_a_new_address_is_said_though_the_link_did_not_change():
    text = PATH.read_text()
    assert "doc != last" in text


def test_oasis_state_away_is_not_fatal(tmp_path):
    bus = netwatch.Bus(str(tmp_path / "nobody.sock"))
    assert bus.publish({"mode": "none"}) is False and bus.last == {"mode": "none"}


def test_oasis_state_accepts_the_topic_netwatch_publishes():
    from oasis.state import core
    assert "ap_fallback.wifi" in core.RETAINED


def test_the_picker_listens_and_does_not_poll():
    js = (PATH.parent / "web" / "wifi-picker.js").read_text()
    code = "\n".join(l for l in js.splitlines() if not l.lstrip().startswith("//"))
    assert "setInterval" not in code and "/api/wifi/status" not in code
    assert "subscribe('ap_fallback.wifi'" in code and "subscribe('system.status'" in code


def test_the_link_quality_is_read_from_proc(tmp_path):
    from oasis.common import sysinfo
    f = tmp_path / "wireless"
    f.write_text("Inter-| sta-|   Quality        |   Discarded packets\n"
                 " face | tus | link level noise |  nwid  crypt   frag  retry   misc | beacon | 22\n"
                 " wlan0: 0000   56.  -54.  -256        0      0      0      0     66        0\n")
    assert sysinfo.wifi_signal(str(f)) == 80
    assert sysinfo.wifi_signal(str(tmp_path / "absent")) is None


def test_the_pill_gets_the_ssid_not_the_profile_name(monkeypatch):
    from types import SimpleNamespace as R
    answers = {"GENERAL.CONNECTION": "netplan-wlan0-MH-500", "802-11-wireless.ssid": "MH-500"}
    monkeypatch.setattr(netwatch, "nm", lambda *a, **k: R(returncode=0, stdout=answers[a[1]] + "\n"))
    assert netwatch.client_ssid() == "MH-500"
    answers["802-11-wireless.ssid"] = ""                    # no SSID on the profile: its name
    assert netwatch.client_ssid() == "netplan-wlan0-MH-500"
