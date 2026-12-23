"""Winlink's sessions in SYSLOG (plugins/winlink/sessions.py), from Pat's event log.
Lines shaped as Pat writes them (.46, 2026-10-22); made-up callsigns."""
import json

from oasis.plugins.winlink import sessions as S


def line(**e):
    return json.dumps(e)


AIR = line(what="connect", network="AX.25", operation="connect ax25:///N0CALL-10?freq=144920",
           freq={"hz": 144920000}, remote_addr="N0CALL-10", success=True)
AIR_X = line(what="exchange", network="AX.25", targetcall="N0CALL-10", start=1000, end=1015,
             sent=["MID1"], received=["MID2", "MID3"], success=True)
TELNET = line(what="connect", network="tcp", operation="connect telnet://N0CALL:secret@cms.example:8772/wl2k",
              remote_addr="192.0.2.1:8772", success=True)
TELNET_X = line(what="exchange", network="tcp", targetcall="WL2K", start=2000, end=2002, sent=[], received=None,
                success=True)


def test_a_session_over_the_air_with_its_frequency_and_messages():
    p = S.Parser()
    assert p.feed(AIR) is None                                  # the exchange says how it went
    data, level = p.feed(AIR_X)
    assert level == "info" and data["syslog"] == "winlink.syslog.session"
    assert data == {"remote": "N0CALL-10", "kind": "ax25", "radio": True, "hz": 144920000,
                    "via": "AX.25 144.920 MHz", "seconds": 15, "sent": 1, "received": 2,
                    "syslog": "winlink.syslog.session"}


def test_a_telnet_session_is_not_radio_and_its_password_is_never_copied():
    p = S.Parser()
    p.feed(TELNET)
    data, _ = p.feed(TELNET_X)
    assert data["radio"] is False and data["via"] == "telnet" and data["received"] == 0
    assert "secret" not in json.dumps(data)


def test_a_failed_call_is_a_warning_with_pats_error():
    p = S.Parser()
    data, level = p.feed(line(what="connect", operation="connect ax25:///N0CALL-10?freq=144920",
                              freq={"hz": 144920000}, error="Dial timeout", success=False))
    assert level == "warning" and data["syslog"] == "winlink.syslog.connect_failed"
    assert (data["remote"], data["via"], data["error"]) == ("N0CALL-10", "AX.25 144.920 MHz", "Dial timeout")
    data, _ = p.feed(line(what="connect", operation="connect telnet://N0CALL:secret@cms.example:8772/",
                          error="dial tcp: no route", success=False))
    assert data["remote"] == "CMS" and "secret" not in json.dumps(data)


def test_a_session_that_breaks_off_is_a_warning():
    p = S.Parser()
    p.feed(AIR)
    data, level = p.feed(line(what="exchange", network="AX.25", targetcall="N0CALL-10", start=1000, end=1000,
                              sent=None, received=None, error="connection lost", success=False))
    assert level == "warning" and data["syslog"] == "winlink.syslog.session_failed"
    assert data["error"] == "connection lost" and data["hz"] == 144920000


def test_other_lines_and_garbage_say_nothing():
    p = S.Parser()
    assert p.feed("not json") is None and p.feed("[1]") is None and p.feed(line(what="other")) is None


def test_the_provider_publishes_each_session():
    out = []
    s = S.Sessions(lambda *a: out.append(a), path="unused", start=False)
    for x in (AIR, AIR_X):
        s.take(x)
    assert [(t, lvl) for t, _d, lvl in out] == [("winlink.session", "info")]
