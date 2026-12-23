"""NWR's traffic source (plugins/nwr/traffic.py): one alert per message,
over at its purge time, acknowledged station-wide, restored from the
recorder after a restart."""
import calendar
import json

import pytest

from oasis.plugins.nwr import same
from oasis.plugins.nwr import traffic as T
from oasis.plugins.traffic import recorder

NOW = calendar.timegm((2026, 10, 2, 15, 40, 0))
TOR = "EAS: ZCZC-WXR-TOR-053033-053061+0045-2751530-KSEW/NWS-"      # issued 15:30, 45 minutes
RWT = "EAS: ZCZC-WXR-RWT-053033+0015-2751535-KSEW/NWS-"


class Clock:
    def __init__(self):
        self.t = NOW

    def __call__(self):
        return self.t


class Timers:
    """threading.Timer's shape; fired by hand."""
    made = []

    def __init__(self, delay, fn, args):
        self.delay, self.fn, self.args, self.cancelled, self.daemon = delay, fn, args, False, False
        Timers.made.append(self)

    def start(self):
        pass

    def cancel(self):
        self.cancelled = True

    def fire(self):
        self.fn(*self.args)


@pytest.fixture
def src(monkeypatch):
    monkeypatch.setattr(same, "table", lambda: {"events": {"TOR": "Tornado Warning"}, "informational": ["RWT"]})
    Timers.made = []
    sent = []
    s = T.Source(lambda topic, data: sent.append((topic, data)), start=False, clock=Clock(), timer=Timers)
    return s, sent


def alerts(sent):
    return [(t, d) for t, d in sent if t.startswith("traffic.")]


def test_three_transmissions_are_one_alert(src):
    s, sent = src
    for _ in range(3):
        s.feed(TOR)
    (topic, row), = alerts(sent)
    assert topic == f"traffic.nwr.{row['id']}" and row["type"] == "alert" and row["source"] == "nwr"
    assert row["event_name"] == "Tornado Warning" and [a["code"] for a in row["areas"]] == ["53033", "53061"]
    assert row["expires"] == calendar.timegm((2026, 10, 2, 16, 15, 0)) and row["acked_at"] is None
    assert sent[-1] == ("nwr.alerts", {"unacked": 1, "in_force": 1})


def test_the_id_is_the_message_so_a_restart_does_not_repeat_it(src):
    s, _ = src
    assert T.alert_id(same.parse(TOR)) == s.feed(TOR)["id"]


def test_an_alert_is_gone_at_its_purge_time(src):
    s, sent = src
    r = s.feed(TOR)
    timer = Timers.made[-1]
    assert timer.delay == r["expires"] - NOW
    timer.fire()
    assert (f"traffic.nwr.{r['id']}", {"gone": True}) in sent


def test_a_suspect_clock_holds_the_alert_for_a_fixed_time(src):
    s, _ = src
    s.clock.t = calendar.timegm((2026, 6, 1, 0, 0, 0))           # weeks away from day 275
    r = s.feed(TOR)
    assert r["clock_suspect"] and Timers.made[-1].delay == T.SUSPECT_HOLD_S


def test_an_ack_is_published_again_and_counted(src):
    s, sent = src
    r = s.feed(TOR)
    s.feed(RWT)
    assert sent[-1][1] == {"unacked": 2, "in_force": 1}           # a test is not in force for the operator
    assert s.handle("nwr.ack", {"ids": [r["id"], "nope"]}, "oasis-web") == {"acked": [r["id"]]}
    topic, row = alerts(sent)[-1]
    assert row["id"] == r["id"] and row["acked_at"] == NOW
    assert sent[-1][1]["unacked"] == 1
    assert s.handle("nwr.ack", {"ids": [r["id"]]}, "oasis-web") == {"acked": []}       # once


def test_an_ack_after_the_alert_is_over_is_recorded_and_still_over(src):
    s, sent = src
    r = s.feed(TOR)
    s.clock.t = r["expires"] + 60
    s.handle("nwr.ack", {"ids": [r["id"]]}, "oasis-web")
    (_, acked), (_, gone) = alerts(sent)[-2:]
    assert acked["acked_at"] == s.clock.t and gone == {"gone": True}


def test_a_bad_ack_is_refused(src):
    from oasis.state.client import Refused
    s, _ = src
    with pytest.raises(Refused):
        s.handle("nwr.ack", {"ids": "all"}, "oasis-web")


def test_restart_reads_the_alerts_back_from_the_recorder(src, tmp_path):
    s, sent = src
    r = s.feed(TOR)
    r_over = dict(s.feed(RWT), heard_at=NOW - 3600, expires=NOW - 60, acked_at=NOW - 30)
    conn = recorder.connect(tmp_path / "traffic.db")
    for row in (dict(r, acked_at=NOW), r_over):
        conn.execute("INSERT INTO heard (id, source, call, type, first_heard, last_heard, data) VALUES (?,?,?,?,?,?,?)",
                     (f"nwr.{row['id']}", "nwr", row["call"], "alert", row["heard_at"], row["heard_at"], json.dumps(row)))
    conn.commit()
    again = []
    s2 = T.Source(lambda topic, data: again.append((topic, data)), start=False, clock=Clock(), timer=Timers)
    s2.restore(conn)
    assert [d["id"] for _, d in alerts(again)] == [r["id"]]           # only what is still in force
    assert again[-1] == ("nwr.alerts", {"unacked": 0, "in_force": 1})
    assert s2.feed(TOR) is None                                         # heard again: the same alert
