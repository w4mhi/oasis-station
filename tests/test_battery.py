"""The battery in oasis-safety (decided 2026-10-19): common/battery.py's judge,
and oasis-safety running a battery reader, judging it, saying it on the bus
and powering the station off when a countdown runs out or the floor holds."""
import json

import pytest

from oasis import __version__
from oasis.common import battery, db, features, safety
from oasis.safety.__main__ import Safety
from oasis.state import client, core

LFP = {"name": "LiFePO4", "empty": 12.0, "full": 13.4, "charging": 13.8, "low": 12.8, "critical": 12.4, "floor": 12.0}


def run(volts_seq, step=3.0, state=None):
    """(state, fired_at) after feeding each reading STEP seconds apart."""
    s, t, fired = state or battery.idle(), 0.0, None
    for v in volts_seq:
        s, fire = battery.evaluate(v, LFP, s, t)
        if fire and fired is None:
            fired = t
        t += step
    return s, fired


def test_the_words_and_the_lamps():
    assert [battery.word(v, LFP) for v in (13.31, 14.0, 12.6, 12.3, None)] == ["good", "charging", "low", "critical", None]
    assert battery.level(12.0, LFP) == 0 and battery.level(13.4, LFP) == 1 and battery.level(14.2, LFP) == 1
    assert battery.level(None, LFP) is None


def test_a_word_on_its_line_does_not_flap():
    # .46, 2026-10-28: 12.79 / 12.80 V on LiFePO4's LOW (12.8) gave 150 SYSLOG lines in an hour.
    shown, lines = "good", 0
    for v in [12.79, 12.80] * 20:
        new = battery.word(v, LFP, shown)
        lines += new != shown
        shown = new
    assert shown == "low" and lines == 1                                 # down at once, once
    assert battery.word(12.89, LFP, "low") == "low" and battery.word(12.90, LFP, "low") == "good"
    assert battery.word(12.45, LFP, "critical") == "critical" and battery.word(12.5, LFP, "critical") == "low"
    assert battery.word(12.85, LFP, "critical") == "low"                 # past CRITICAL, still near LOW
    assert battery.word(13.75, LFP, "charging") == "charging" and battery.word(13.65, LFP, "charging") == "good"
    assert battery.word(12.3, LFP, "good") == "critical"                 # worse is never held back


def test_the_view_takes_the_word_shown_before():
    line = {"volts": 12.85, "battery": LFP}
    assert battery.view(True, line, 100, 0, 101, "low")["state"] == "low"
    assert battery.view(True, line, 100, 0, 101)["state"] == "good"


def test_a_sag_never_arms_only_a_held_low_does():
    # A transmitter pulls the voltage down for seconds: a minute is what counts.
    s, fired = run([12.3] * 10 + [13.0] + [12.3] * 10)
    assert s["mode"] == "idle" and fired is None
    s, _ = run([12.3] * 21)                         # 60 s held
    assert s["mode"] == "armed" and s["reason"] == "battery" and not s["hard"]


def test_critical_held_counts_down_sixty_seconds_then_powers_off():
    s, fired = run([12.3] * 50)
    assert s["mode"] == "tripped" and fired == pytest.approx(120.0)       # 60 s held + 60 s countdown


def test_the_countdown_stands_down_when_the_battery_recovers():
    s, _ = run([12.3] * 21)
    s, fire = battery.evaluate(12.9, LFP, s, 70.0)
    assert s["mode"] == "idle" and not fire


def test_a_cancel_holds_then_warns_again_and_the_floor_is_never_cancelled():
    s, _ = run([12.3] * 21)
    s, ok = battery.cancel(s, 10, 63.0)
    assert ok and s["mode"] == "cooldown"
    s, _ = battery.evaluate(12.3, LFP, s, 70.0)
    assert s["mode"] == "cooldown"
    s, _ = battery.evaluate(12.3, LFP, s, 74.0)
    assert s["mode"] == "armed" and s["deadline"] == 74.0 + battery.COUNTDOWN_S       # a new countdown
    floor = dict(battery.idle(), mode="armed", reason=battery.FLOOR, hard=True, deadline=99)
    assert battery.cancel(floor, 10, 0)[1] is False


def test_under_the_floor_for_a_minute_powers_off_whatever_was_cancelled():
    s, _ = run([12.3] * 21)
    s, _ = battery.cancel(s, 10, 63.0)
    for i in range(25):
        s, fire = battery.evaluate(11.8, LFP, s, 66.0 + 3 * i)
        if fire:
            break
    assert fire and s["mode"] == "tripped" and s["reason"] == "battery_floor" and s["hard"]


def test_an_unknown_reading_freezes_and_never_clears_a_countdown():
    s, _ = run([12.3] * 21)
    frozen, fire = battery.evaluate(None, LFP, s, 500.0)
    assert frozen == s and not fire                 # no reading: not low, not recovered, not fired
    assert battery.evaluate(11.0, None, battery.idle(), 0) == (battery.idle(), False)   # no thresholds: nothing


def test_what_system_health_reads():
    assert battery.view(False, None, None, None, 0) == {"state": "none"}
    assert battery.view(True, {"setup": False}, None, 0, 5)["state"] == "unset"
    assert battery.view(True, None, None, 0, 10)["state"] == "starting"
    assert battery.view(True, None, None, 0, 61)["state"] == "no_signal"
    v = battery.view(True, {"volts": 13.31, "temp_c": 21.25, "rssi": -63, "model": "Smart Battery Sense (Rev2)",
                             "battery": LFP}, 100, 0, 101)
    assert v["state"] == "good" and v["volts"] == 13.31 and v["heard"] == 100 and 0.9 < v["level"] < 1
    gone = battery.view(True, {"volts": 13.31, "battery": LFP}, 100, 0, 161)
    assert gone["state"] == "no_signal" and gone["volts"] == 13.31          # the last known, for the drawer
    assert battery.view(True, {"error": "key"}, None, 0, 61)["key_error"] is True


def test_syslog_hears_a_fall_and_the_way_back_not_the_first_reading():
    assert battery.changed({"state": "starting"}, {"state": "good", "volts": 13.3}) == []
    (topic, data, level), = battery.changed({"state": "good"}, {"state": "low", "volts": 12.6})
    assert topic == "safety.battery_changed" and data["state"] == "low" and level == "warning"
    assert battery.changed({"state": "low"}, {"state": "critical"})[0][2] == "error"
    assert battery.changed({"state": "critical"}, {"state": "good"})[0][2] == "info"
    assert battery.changed({"state": "good"}, {"state": "no_signal"})[0][2] == "warning"


# -- oasis-safety with a battery ----------------------------------------------------------------

class FakePub:
    def __init__(self):
        self.sent = []

    def send(self, topic, data, level=None):
        self.sent.append((topic, data))
        return True

    def last(self, topic):
        return next((d for t, d in reversed(self.sent) if t == topic), None)


class FakeReadings:
    def read(self):
        return {"temp_c": 50, "cpu_pct": 10, "mem_pct": 20, "disk_pct": 30, "under_voltage": False}


class FakeReader:
    def __init__(self):
        self.module, self.queue = None, []

    def want(self, module):
        self.module = module

    def drain(self):
        out, self.queue = self.queue, []
        return out


@pytest.fixture
def station(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))         # the battery clock's file: never the repo's data/
    conn = db.connect(tmp_path / "state.db")
    safety.seed(conn)
    t = [0.0]
    off = []
    reader = FakeReader()
    pub = FakePub()
    s = Safety(conn, pub, FakeReadings(), stop=lambda u: None, clock=lambda: t[0], reader=reader,
               power_off=lambda: off.append(t[0]))
    yield {"s": s, "conn": conn, "t": t, "off": off, "reader": reader, "pub": pub}
    conn.close()


def feed(st, volts, seconds, step=3.0):
    for _ in range(int(seconds / step)):
        st["reader"].queue.append({"volts": volts, "temp_c": 21.0, "rssi": -60, "model": "Smart Battery Sense",
                                   "battery": LFP})
        st["s"].tick()
        st["t"][0] += step


def test_no_battery_feature_no_reader_and_nothing_fires(station):
    feed(station, 11.0, 300)                         # readings with nothing installed: never read
    assert station["reader"].module is None and station["off"] == []
    assert station["pub"].last("safety.battery") == {"state": "none"}


def test_the_reader_runs_with_the_feature_and_the_battery_is_said(station):
    db.record_installed(station["conn"], "victron", __version__)
    feed(station, 13.31, 6)
    assert station["reader"].module == "oasis.plugins.victron.reader"
    view = station["pub"].last("safety.battery")
    assert view["state"] == "good" and view["volts"] == 13.31 and view["feature"] == "victron"


def test_critical_held_shows_the_countdown_cancel_holds_then_it_powers_off(station):
    db.record_installed(station["conn"], "victron", __version__)
    feed(station, 12.3, 66)
    status = station["pub"].last("safety.status")
    assert status["mode"] == "armed" and status["reason"] == "battery" and status["value"] == 12.3
    assert station["s"].request("safety.cancel", {}, "oasis-web") == {"mode": "cooldown"}
    feed(station, 12.3, 90)                          # warned again after 10 s, then a full minute
    assert len(station["off"]) == 1
    topics = [r[0] for r in station["conn"].execute("SELECT topic FROM event WHERE source = 'oasis-safety' ORDER BY id")]
    assert topics.index("safety.cancelled") < topics.index("safety.tripped") < topics.index("safety.shutdown")
    data = json.loads(station["conn"].execute(
        "SELECT data FROM event WHERE topic = 'safety.shutdown'").fetchone()[0])
    assert data == {"reason": "battery", "value": 12.3}


def test_the_floor_is_not_cancelled(station):
    db.record_installed(station["conn"], "victron", __version__)
    feed(station, 11.8, 66)
    assert len(station["off"]) == 1 and station["pub"].last("safety.status")["hard"] is True
    with pytest.raises(client.Refused):
        station["s"].request("safety.cancel", {}, "oasis-web")


def test_a_silent_sensor_never_powers_off(station):
    db.record_installed(station["conn"], "victron", __version__)
    feed(station, 12.3, 30)
    for _ in range(100):                             # five minutes with nothing heard
        station["s"].tick()
        station["t"][0] += 3
    assert station["off"] == [] and station["pub"].last("safety.battery")["state"] == "no_signal"


def test_oasis_state_relays_the_battery_and_its_poweroff():
    assert "safety.battery" in core.RETAINED and {"safety.shutdown", "safety.battery_changed"} <= core.LOGGED
    assert features.battery_reader({"victron"}) == ("victron", "oasis.plugins.victron.reader")
    assert features.battery_reader(set()) == (None, None)


def test_the_clock_starts_on_the_first_reading_and_on_a_new_battery():
    assert battery.clock(None, None, 100.0) == (100.0, "first")
    assert battery.clock(50.0, 97.0, 100.0) == (50.0, None)               # readings every few seconds
    assert battery.clock(50.0, 60.0, 100.0) == (50.0, None)               # a Bluetooth gap: the same battery
    assert battery.clock(50.0, 100.0 - battery.SWAP_S, 100.0) == (100.0, "swap")
    assert battery.clock(50.0, None, 100.0) == (50.0, None)               # oasis-safety restarted: kept


def test_the_clock_is_kept_restarted_by_a_new_battery_and_by_the_pin(station, tmp_path):
    s = station["s"]
    with pytest.raises(Exception):
        s.request("safety.battery_clock", {}, "oasis-web")                 # nothing to reset yet
    db.record_installed(station["conn"], "victron", __version__)
    feed(station, 13.32, 9)
    first = station["pub"].last("safety.battery")["since"]
    assert json.loads((tmp_path / "battery-clock.json").read_text()) == {"since": first}
    station["t"][0] += 300                                                  # the battery off for 5 min
    feed(station, 13.35, 3)
    assert station["pub"].last("safety.battery")["since"] > first
    assert s.request("safety.battery_clock", {}, "W4MHI's phone")["since"] == station["t"][0]
    told = station["t"][0] - 3600                                           # the swap the station missed: an hour ago
    assert s.request("safety.battery_clock", {"since": told}, "W4MHI's phone")["since"] == told
    for bad in (station["t"][0] + 3600, station["t"][0] - battery.START_MAX_S - 1, "10:00", True):
        with pytest.raises(client.Refused):
            s.request("safety.battery_clock", {"since": bad}, "W4MHI's phone")
    assert s.battery_on == told                                              # a refused start changes nothing
    whys = [json.loads(r[0])["why"] for r in station["conn"].execute(
        "SELECT data FROM event WHERE topic = 'safety.battery_clock' ORDER BY id")]
    assert whys == ["first", "swap", "operator", "set"]
    again = Safety(station["conn"], FakePub(), FakeReadings(), stop=lambda u: None, clock=lambda: 0.0,
                   reader=FakeReader(), power_off=lambda: None)
    assert again.battery_on == told                                         # a restart keeps it
