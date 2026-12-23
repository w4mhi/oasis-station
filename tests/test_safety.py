"""The safety service (decided 2026-09-30): its decisions, what it does when
it fires, and how oasis-state and the reconciler defer to it."""
import asyncio
import json

import pytest

from oasis import __version__
from oasis.common import db, devices, features, safety, units
from oasis.safety.__main__ import Safety
from oasis.state import core
from oasis.state.core import State
from oasis.state.reconciler import Reconciler

CFG = {"soft": {"temp_c": 80, "cpu_pct": 95, "mem_pct": 92, "disk_pct": 97}, "hard": {"temp_c": 85},
       "warn": {"disk_pct": 90}, "tick_s": 3, "confirm_ticks": 3, "countdown_s": 30, "rewarn_s": 10}
COOL = {"temp_c": 50, "cpu_pct": 10, "mem_pct": 40, "disk_pct": 50}


def hot(**kw):
    return dict(COOL, **kw)


def run_ticks(stats_seq, start=0.0, step=3.0, state=None):
    state, fired, now = state or safety.idle(), [], start
    for stats in stats_seq:
        state, fire = safety.evaluate(stats, CFG, state, now)
        fired.append(fire)
        now += step
    return state, fired, now


# -- the thresholds ---------------------------------------------------------------

def test_the_defaults_are_copied_into_state_db_and_read_from_there(tmp_path):
    conn = db.connect(tmp_path / "state.db")
    safety.seed(conn)
    cfg = safety.thresholds(conn)
    assert cfg["soft"] == {"temp_c": 80, "cpu_pct": 95, "mem_pct": 92, "disk_pct": 97}
    assert cfg["hard"] == {"temp_c": 85} and cfg["warn"] == {"disk_pct": 90}
    assert cfg["countdown_s"] == 30 and cfg["confirm_ticks"] == 3 and cfg["rewarn_s"] == 10
    conn.execute("UPDATE safety_threshold SET value = 75 WHERE key = 'soft.temp_c'")
    safety.seed(conn)                                         # a value already there is kept
    assert safety.thresholds(conn)["soft"]["temp_c"] == 75
    conn.close()


def test_the_hard_ceiling_is_above_the_soft_limit():
    d = safety.defaults()
    assert d["hard.temp_c"] > d["soft.temp_c"]


# -- the decisions ----------------------------------------------------------------

def test_a_spike_never_arms_only_a_held_reading_does():
    state, fired, _ = run_ticks([hot(cpu_pct=99), hot(cpu_pct=99), COOL, hot(cpu_pct=99), hot(cpu_pct=99)])
    assert state["mode"] == safety.IDLE and not any(fired)
    state, _, _ = run_ticks([hot(cpu_pct=99)] * 3)
    assert state["mode"] == safety.ARMED and state["reason"] == "cpu_pct"


def test_a_held_overload_stops_everything_when_the_countdown_runs_out():
    state, fired, now = run_ticks([hot(temp_c=81)] * 3)       # armed at t=6, deadline 36
    assert state["deadline"] == 36 and not any(fired)
    state, fire = safety.evaluate(hot(temp_c=81), CFG, state, 35)
    assert not fire
    state, fire = safety.evaluate(hot(temp_c=81), CFG, state, 36)
    assert fire and state["mode"] == safety.TRIPPED and not state["hard"]


def test_the_countdown_stands_down_when_the_load_goes():
    state, _, _ = run_ticks([hot(mem_pct=93)] * 3)
    before = state
    state, fire = safety.evaluate(COOL, CFG, state, 10)
    assert state["mode"] == safety.IDLE and not fire
    assert safety.edges(before, state, fire, COOL, 10) == [("safety.recovered", {"reason": "mem_pct"}, "info")]


def test_a_cancel_holds_ten_seconds_then_warns_again_with_a_new_countdown():
    state, _, _ = run_ticks([hot(temp_c=82)] * 3)
    state, ok = safety.cancel(state, CFG, 10)
    assert ok and state["mode"] == safety.COOLDOWN and state["until"] == 20
    state, fire = safety.evaluate(hot(temp_c=82), CFG, state, 19)
    assert state["mode"] == safety.COOLDOWN and not fire
    before = state
    state, fire = safety.evaluate(hot(temp_c=82), CFG, state, 20)
    assert state["mode"] == safety.ARMED and state["deadline"] == 50 and not fire
    (topic, data, level), = safety.edges(before, state, fire, hot(temp_c=82), 20)
    assert topic == "safety.armed" and data["again"] is True and data["seconds"] == 30


def test_only_a_countdown_can_be_cancelled():
    assert safety.cancel(safety.idle(), CFG, 0) == (safety.idle(), False)
    tripped = {**safety.idle(), "mode": safety.TRIPPED, "reason": "temp_c"}
    assert safety.cancel(tripped, CFG, 0)[1] is False


def test_the_hard_ceiling_stops_everything_at_once_and_cannot_be_cancelled():
    before = safety.idle()
    state, fire = safety.evaluate(hot(temp_c=86), CFG, before, 0)
    assert fire and state["mode"] == safety.TRIPPED and state["hard"]
    assert safety.cancel(state, CFG, 1)[1] is False
    (topic, data, level), = safety.edges(before, state, fire, hot(temp_c=86), 0)
    assert topic == "safety.tripped" and data == {"reason": "temp_c", "value": 86, "hard": True} and level == "error"
    # Also from inside a countdown or a cancel.
    armed, _, _ = run_ticks([hot(temp_c=81)] * 3)
    assert safety.evaluate(hot(temp_c=85), CFG, armed, 7)[1] is True


def test_a_stop_stays_until_the_hazard_passes_then_says_so_once():
    state, _ = safety.evaluate(hot(temp_c=86), CFG, safety.idle(), 0)
    again, fire = safety.evaluate(hot(temp_c=86), CFG, state, 3)
    assert again["mode"] == safety.TRIPPED and not fire           # never fires twice
    cleared, fire = safety.evaluate(COOL, CFG, again, 6)
    assert cleared["mode"] == safety.IDLE
    assert safety.edges(again, cleared, fire, COOL, 6) == [("safety.cleared", {"reason": "temp_c"}, "info")]


def test_a_reading_that_could_not_be_taken_never_trips():
    state, fired, _ = run_ticks([{"temp_c": None, "cpu_pct": None, "mem_pct": None, "disk_pct": None}] * 5)
    assert state["mode"] == safety.IDLE and not any(fired)


def test_warnings_are_said_once_and_a_disk_warning_does_not_flap_at_its_edge():
    on, out = safety.warnings(CFG, hot(disk_pct=90.5), set())
    assert on == {"disk_pct"} and out == [("safety.warning", {"reason": "disk_pct", "value": 90.5}, "warning")]
    on, out = safety.warnings(CFG, hot(disk_pct=89.0), on)       # under 90, over 88: still on
    assert on == {"disk_pct"} and out == []
    on, out = safety.warnings(CFG, hot(disk_pct=87.0), on)
    assert on == set() and out == [("safety.warning_over", {"reason": "disk_pct"}, "info")]
    on, out = safety.warnings(CFG, dict(COOL, under_voltage=True), set())
    assert on == {"under_voltage"} and out[0][1] == {"reason": "under_voltage", "value": None}


# -- oasis-safety, acting ------------------------------------------------------------

class FakePub:
    def __init__(self):
        self.sent = []

    def send(self, topic, data, level=None):
        self.sent.append((topic, data))
        return True


class FakeReadings:
    def __init__(self, seq):
        self.seq = list(seq)

    def read(self):
        return self.seq.pop(0) if len(self.seq) > 1 else self.seq[0]


@pytest.fixture
def conn(tmp_path, monkeypatch):
    c = db.connect(tmp_path / "state.db")
    safety.seed(c)
    real = features.service_providers()
    monkeypatch.setattr(features, "service_providers", lambda: {
        **real, "adsb": {"plugin": "adsb", "units": ["dump1090-fa"], "page": None},
        "aprs": {"plugin": "aprs", "units": ["graywolf"], "page": None},
        "feed": {"plugin": "aprs", "units": ["oasis-aprs-feed", "oasis-aprs-relay.service"], "page": None}})
    db.record_installed(c, "adsb", __version__)
    db.record_installed(c, "aprs", __version__)
    yield c
    c.close()


def test_a_trip_stops_every_service_and_only_a_human_starts_them_again(conn):
    stopped = []
    pub = FakePub()
    clock = iter(range(0, 1000, 3))
    s = Safety(conn, pub, FakeReadings([hot(temp_c=86)]), stop=lambda u: stopped.append(u), clock=lambda: next(clock))
    s.tick()
    assert sorted(stopped) == ["dump1090-fa.service", "graywolf.service", "oasis-aprs-feed.service",
                               "oasis-aprs-relay.service"]
    assert stopped.index("oasis-aprs-relay.service") < stopped.index("oasis-aprs-feed.service")   # reverse order
    assert devices.intents(conn).get("adsb") is False and devices.intents(conn).get("feed") is False
    rows = [r[0] for r in conn.execute("SELECT topic FROM event WHERE source = 'oasis-safety' ORDER BY id")]
    assert rows == ["safety.tripped", "safety.stopped"]                      # written here, before anything else
    published = [t for t, _ in pub.sent]
    # Its status says "tripped" before the units go down: the reconciler holds first.
    assert published.index("safety.status") < published.index("safety.stopped")
    assert pub.sent[published.index("safety.status")][1]["mode"] == "tripped"


def test_automatic_services_and_what_keeps_the_station_reachable_are_never_stopped(conn):
    from oasis.safety.__main__ import stoppable
    db.record_installed(conn, "webssh", __version__)
    targets = stoppable(conn)
    assert "gps" not in targets and "webssh" not in targets
    assert all("webssh" not in u and "netwatch" not in u and "traffic" not in u for us in targets.values() for u in us)


def test_cancel_through_the_provided_call(conn):
    pub = FakePub()
    t = [0]
    s = Safety(conn, pub, FakeReadings([hot(temp_c=81)]), stop=lambda u: None, clock=lambda: t[0])
    from oasis.state import client
    with pytest.raises(client.Refused) as exc:
        s.request("safety.cancel", {}, "oasis-web")
    assert exc.value.code == "safety.nothing_to_cancel"
    for _ in range(3):
        s.tick()
        t[0] += 3
    assert s.state["mode"] == "armed"
    assert s.request("safety.cancel", {}, "oasis-web") == {"mode": "cooldown"}
    row = conn.execute("SELECT data FROM event WHERE topic = 'safety.cancelled'").fetchone()
    assert json.loads(row[0])["by"] == "oasis-web"


# -- oasis-state and the reconciler ---------------------------------------------------

@pytest.fixture
def st(tmp_path):
    c = db.connect(tmp_path / "state.db")
    s = State(c)
    s.start()
    yield s
    c.close()


def test_oasis_state_relays_safety_events_and_never_stores_them_twice(st):
    assert st.accepts("safety.tripped") and st.accepts("safety.status")
    before = st.conn.execute("SELECT COUNT(*) FROM event").fetchone()[0]
    (env,) = st.relay("safety.tripped", {"reason": "temp_c", "value": 86, "hard": True}, "oasis-safety", "error")
    assert env["logged"] is True and env["level"] == "error"
    assert st.conn.execute("SELECT COUNT(*) FROM event").fetchone()[0] == before
    out = st.relay("safety.stopped", {"services": ["adsb"]}, "oasis-safety", "error")
    assert [e["topic"] for e in out] == ["safety.stopped", "hardware.services"]   # intents changed


def test_the_reconciler_starts_nothing_while_safety_holds(st, monkeypatch):
    class System:
        calls = []

        def stopping(self):
            return False

        def states(self, us):
            return {u: "inactive" for u in us}

        def act(self, action, unit):
            self.calls.append((action, unit))
            return True, ""

        def helper(self, *a):
            return True, ""

    db.record_installed(st.conn, "webssh", __version__)
    st.relay("safety.status", {"mode": "armed", "reason": "temp_c"}, "oasis-safety")
    assert st.holds()
    system = System()
    rec = Reconciler(st, lambda e: None, system, lambda: 1000.0)
    asyncio.run(rec.tick())
    assert system.calls == []
    st.relay("safety.status", {"mode": "idle"}, "oasis-safety")
    asyncio.run(rec.tick())
    assert system.calls == [("start", "oasis-webssh.service")]


def test_the_cancel_call_has_a_provider_or_says_so():
    assert "safety.cancel" in core.PROVIDED_CALLS


def test_the_unit_restarts_itself_and_does_not_wait_for_oasis_state():
    text = units.safety("oasis", "/opt/oasis", "/opt/oasis/.venv/bin/python", "/opt/oasis/data")
    assert "Restart=always" in text and "-m oasis.safety" in text
    assert "oasis-state" not in text.split("[Service]")[0]


def test_every_radio_under_cat_is_stopped_and_stays_stopped(conn):
    from oasis.safety.__main__ import stoppable
    db.record_installed(conn, "cat", __version__)
    a = devices.seen(conn, "ic-705", "11111111")
    b = devices.seen(conn, "ic-705", "22222222")
    devices.assign(conn, a, "cat", "cat")
    devices.assign(conn, b, "cat", "cat")
    targets = stoppable(conn)
    assert "cat" not in targets
    assert targets["cat@11111111"] == ["oasis-cat@0.service", "oasis-rigctld@0.service"]
    assert targets["cat@22222222"] == ["oasis-cat@1.service", "oasis-rigctld@1.service"]
    stopped = []
    Safety(conn, FakePub(), FakeReadings([]), stop=stopped.append).stop_all()
    assert {"oasis-cat@0.service", "oasis-cat@1.service"} <= set(stopped)
    assert devices.intents(conn)["cat@11111111"] is False and devices.intents(conn)["cat@22222222"] is False
