"""A Winlink connect logged as it starts, with who started it (plugins/winlink/connects.py)."""
from oasis.plugins.winlink import connects


def test_a_connect_says_the_station_the_frequency_and_who(monkeypatch):
    sent = []
    monkeypatch.setattr(connects.client, "publish_once", lambda *a, **kw: sent.append(a) or True)
    connects.record("pat-gate", "N0CALL-10", 144920000, "Dan tablet")
    connects.record("oasis-web", "WL2K", None, "the station's own screen")
    (src, topic, data), (_, _, plain) = sent
    assert (src, topic) == ("pat-gate", "winlink.connect")
    assert data == {"to": "N0CALL-10", "by": "Dan tablet", "hz": 144920000, "mhz": "144.920", "syslog": "winlink.syslog.connect_freq"}
    assert plain["syslog"] == "winlink.syslog.connect" and "hz" not in plain
