"""The gateway's sessions (plugins/rmsgw/sessions.py): rmsgw's Login and
Logout lines (rmsgw/log_login.c, log_logout.c) into one SYSLOG event."""
import json
from pathlib import Path

from oasis.plugins.rmsgw import sessions

LANG = Path(__file__).resolve().parents[3] / "src" / "oasis" / "configuration" / "rmsgw" / "languages"


def rec(pid, msg):
    return {"_PID": pid, "MESSAGE": msg + "\n"}


def test_a_login_and_its_logout_are_one_session():
    out = sessions.parse([rec("10", "Login N0CALL-1  on drw0 connected to cms.winlink.org"),
                          rec("10", "Logout N0CALL-1  tx:1234 rx:567 42.5s 42.4 Bytes/s (0)")])
    assert out == [{"caller": "N0CALL-1", "port": "drw0", "cms": "cms.winlink.org", "tx": 1234, "rx": 567,
                    "seconds": 42.5, "code": 0}]


def test_two_connections_at_once_are_told_apart_by_their_process():
    out = sessions.parse([rec("1", "Login N0CALL-1 on drw0 connected to a"), rec("2", "Login N0CALL-2 on btk connected to b"),
                          rec("1", "Logout N0CALL-1 tx:1 rx:2 3.0s 1.0 Bytes/s (0)"),
                          rec("2", "Logout N0CALL-2 tx:4 rx:5 6.0s 1.5 Bytes/s (-1)")])
    assert [(s["caller"], s["port"], s["code"]) for s in out] == [("N0CALL-1", "drw0", 0), ("N0CALL-2", "btk", -1)]


def test_a_logout_alone_and_other_lines():
    out = sessions.parse([rec("3", "Channel: radio on drw0 (145030000 Hz, mode 0)"), {"MESSAGE": [1, 2]},
                          rec("3", "Logout N0CALL-3 tx:0 rx:0 1.0s 0.0 Bytes/s (2)")])
    assert out == [{"caller": "N0CALL-3", "port": None, "cms": None, "tx": 0, "rx": 0, "seconds": 1.0, "code": 2}]


def test_a_session_is_published_with_its_text_and_level():
    sent = []
    s = sessions.Sessions(None, lambda *a: sent.append(a), start=False)
    s.take(rec("9", "Login N0CALL-1 on drw0 connected to c"))
    s.take(rec("9", "Logout N0CALL-1 tx:1 rx:1 1.0s 2.0 Bytes/s (0)"))
    s.take(rec("8", "Logout N0CALL-2 tx:1 rx:1 1.0s 2.0 Bytes/s (5)"))
    assert [(t, d["syslog"], lvl) for t, d, lvl in sent] == [("rmsgw.session", "rmsgw.syslog.session", "info"),
                                                            ("rmsgw.session", "rmsgw.syslog.session_failed", "warning")]
    for lang in ("en.json", "ro.json"):
        texts = json.loads((LANG / lang).read_text())
        for _t, d, _l in sent:
            texts[d["syslog"]].format(**d)                  # every placeholder is in the data
