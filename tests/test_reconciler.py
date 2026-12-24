"""The reconciler inside oasis-state, against a fake systemd: what it starts,
stops and says, and that the operator's START counts for this boot only."""
import asyncio
import json

import pytest

from oasis import __version__
from oasis.common import db, devices, features
from oasis.state.core import State
from oasis.state.reconciler import Reconciler


class FakeSystemd:
    def __init__(self, states=None, fail=()):
        self.units = dict(states or {})
        self.fail = set(fail)
        self.calls = []
        self.shutdown = False

    def stopping(self):
        return self.shutdown

    def states(self, units):
        return {u: self.units.get(u, "inactive") for u in units}

    def act(self, action, unit):
        self.calls.append((action, unit))
        if unit in self.fail:
            self.units[unit] = "failed"
            return False, "Job failed"
        self.units[unit] = "active" if action in ("start", "restart") else "inactive"
        return True, ""

    def helper(self, name, args):
        self.calls.append(("helper", name, *args))
        return True, ""


@pytest.fixture
def st(tmp_path):
    conn = db.connect(tmp_path / "state.db")
    s = State(conn)
    s.start()
    yield s
    conn.close()


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


def run(rec):
    return asyncio.run(rec.tick())


def topics(events):
    return [e["topic"] for e in events]


def history(events):
    """The reconciler's own events: what SYSLOG lists."""
    return [e for e in events if e["topic"].startswith("service.")]


def test_web_ssh_is_kept_running_while_installed(st):
    system = FakeSystemd()
    rec = Reconciler(st, lambda e: None, system, Clock())
    assert run(rec) == [] and system.calls == []                    # not installed: nothing to keep
    db.record_installed(st.conn, "webssh", __version__)
    events = run(rec)
    assert system.calls == [("start", "oasis-webssh.service")]
    start = next(e for e in events if e["topic"] == "service.start")
    assert start["data"] == {"service": "webssh", "base": True, "attempt": 1, "why": "start"}
    assert run(rec) == [] or "service.start" not in topics(run(rec))   # running: left alone


def test_a_unit_that_dies_is_reported_and_restarted_after_confirming(st):
    db.record_installed(st.conn, "webssh", __version__)
    system = FakeSystemd({"oasis-webssh.service": "active"})
    clock = Clock()
    rec = Reconciler(st, lambda e: None, system, clock)
    run(rec)
    system.units["oasis-webssh.service"] = "failed"
    clock.now += 5
    first = run(rec)
    assert history(first) == [] and system.calls == []                 # not confirmed yet: no warning
    clock.now += 5
    assert history(run(rec)) == []
    clock.now += 5
    third = run(rec)
    assert system.calls == [("start", "oasis-webssh.service")]
    failed = next(e for e in third if e["topic"] == "service.failed")
    assert failed["level"] == "warning" and failed["data"]["state"] == "failed"
    assert "service.start" in topics(third)


def test_a_reboot_stopping_a_unit_is_no_failure(st):
    db.record_installed(st.conn, "webssh", __version__)
    system = FakeSystemd()
    clock = Clock()
    rec = Reconciler(st, lambda e: None, system, clock)
    run(rec)                                                          # started: attempt 1
    system.calls.clear()
    system.units["oasis-webssh.service"], system.shutdown = "inactive", True
    for _ in range(5):
        clock.now += 200                                              # past the ladder's next try
        assert history(run(rec)) == []
    assert system.calls == []


def test_a_restart_from_outside_is_info_never_a_failure(st):
    db.record_installed(st.conn, "webssh", __version__)
    system = FakeSystemd({"oasis-webssh.service": "active"})
    clock = Clock()
    rec = Reconciler(st, lambda e: None, system, clock)
    run(rec)
    system.units["oasis-webssh.service"] = "deactivating"            # caught mid-restart (.46, 2026-10-22)
    clock.now += 1
    assert history(run(rec)) == []
    system.units["oasis-webssh.service"] = "active"
    clock.now += 1
    back = history(run(rec))
    assert topics(back) == ["service.restart"] and back[0]["level"] == "info" and system.calls == []
    assert history(run(rec)) == []                                    # said once


def test_a_restart_from_outside_that_fails_is_a_warning_and_retried(st):
    db.record_installed(st.conn, "webssh", __version__)
    system = FakeSystemd({"oasis-webssh.service": "active"})
    clock = Clock()
    rec = Reconciler(st, lambda e: None, system, clock)
    run(rec)
    system.units["oasis-webssh.service"] = "deactivating"
    run(rec)
    system.units["oasis-webssh.service"] = "failed"
    clock.now += 5
    run(rec)
    clock.now += 5
    third = run(rec)
    assert "service.restart" not in topics(third)
    assert next(e for e in third if e["topic"] == "service.failed")["data"]["state"] == "failed"
    assert system.calls == [("start", "oasis-webssh.service")]


@pytest.fixture
def adsb(st, monkeypatch):
    """ADS-B as if its plugin existed and were installed (it is next), with a configure helper."""
    real_providers, real_manifest = features.service_providers(), features.manifest
    monkeypatch.setattr(features, "service_providers", lambda: {
        **real_providers, "adsb": {"plugin": "adsb", "units": ["dump1090-fa"], "page": None,
                                   "configure": "adsb-configure"}})
    monkeypatch.setattr(features, "manifest", lambda pid: {"services": {"adsb": {"configure": "adsb-configure"}}}
                        if pid == "adsb" else real_manifest(pid))
    db.record_installed(st.conn, "adsb", __version__)
    sdr = devices.seen(st.conn, "rtl-sdr", "00000042")
    st.presence[sdr] = True
    return sdr


def test_connect_configures_the_device_then_starts_and_stop_stops(st, adsb):
    system = FakeSystemd()
    rec = Reconciler(st, lambda e: None, system, Clock())
    st.call("assign", {"device": adsb, "port": "rx", "route": ["adsb"]}, "oasis-web")
    run(rec)
    assert system.calls[0][:2] == ("helper", "adsb-configure")
    assert ("--identity", "00000042") == system.calls[0][4:6]
    assert system.calls[1] == ("start", "dump1090-fa.service")
    st.call("set_intent", {"service": "adsb", "running": False}, "oasis-web")
    events = run(rec)
    assert system.calls[-1] == ("stop", "dump1090-fa.service")
    stop = next(e for e in events if e["topic"] == "service.stop")
    assert (stop["data"]["why"], stop["level"]) == ("stopped", "warning")       # every stop is a warning


def test_syslog_levels_starts_and_connects_are_info_stops_and_disconnects_warnings(st, adsb):
    system = FakeSystemd()
    rec = Reconciler(st, lambda e: None, system, Clock())
    _, out = st.call("assign", {"device": adsb, "port": "rx", "route": ["adsb"]}, "oasis-web")
    assert [(e["topic"], e["level"]) for e in out if e["topic"].startswith("hardware.assigned")] == [("hardware.assigned", "info")]
    start = next(e for e in run(rec) if e["topic"] == "service.start")
    assert start["level"] == "info"
    _, out = st.call("set_intent", {"service": "adsb", "running": False}, "oasis-web")
    assert next(e for e in out if e["topic"] == "hardware.intent")["level"] == "warning"
    _, out = st.call("set_intent", {"service": "adsb", "running": True, "by": "Phone"}, "oasis-web")
    started = next(e for e in out if e["topic"] == "hardware.intent")
    assert started["level"] == "info" and started["data"]["by"] == "Phone"          # who pressed, in SYSLOG
    _, out = st.call("unassign", {"device": adsb, "port": "rx"}, "oasis-web")
    assert next(e for e in out if e["topic"] == "hardware.released")["level"] == "warning"


def test_cat_is_configured_with_the_radios_hamlib_model_then_oasis_cat_first(st):
    db.record_installed(st.conn, "cat", __version__)
    radio = devices.seen(st.conn, "ic-705", "IC-705 12004094")
    st.presence[radio] = True
    system = FakeSystemd()
    rec = Reconciler(st, lambda e: None, system, Clock())
    st.call("assign", {"device": radio, "port": "cat", "route": ["cat"]}, "oasis-web")
    run(rec)
    helper = system.calls[0]
    assert helper[:2] == ("helper", "cat-configure") and radio == "IC-705-12004094"
    assert json.loads(helper[helper.index("--cat") + 1]) == {"rig": 3085, "baud": 115200, "serial": "8N1",
                                                             "handshake": "none", "civ": "", "ptt": "cat",
                                                             "line_by": "", "by": "serial"}
    assert helper[helper.index("--slot") + 1] == "0"
    assert system.calls[1:] == [("start", "oasis-cat@0.service"), ("start", "oasis-rigctld@0.service")]



def test_a_radio_set_back_to_none_stops_its_cat(st):
    # .46, 2026-10-19: the DigiRig's radio back to none, CAT's connection gone with it,
    # and oasis-cat@0 kept the serial port open beside Direwolf, with nothing to stop it.
    db.record_installed(st.conn, "cat", __version__)
    rig = devices.seen(st.conn, "digirig", "aaaa")
    st.presence[rig] = True
    devices.set_params(st.conn, rig, {"rig": 1022})
    system = FakeSystemd()
    rec = Reconciler(st, lambda e: None, system, Clock())
    st.call("assign", {"device": rig, "port": "cat", "route": ["cat"]}, "oasis-web")
    run(rec)
    assert system.units["oasis-cat@0.service"] == "active" and system.units["oasis-rigctld@0.service"] == "active"
    devices.set_params(st.conn, rig, {"rig": 0})
    system.calls.clear()
    run(rec)
    assert ("stop", "oasis-cat@0.service") in system.calls and ("stop", "oasis-rigctld@0.service") in system.calls
    assert "cat@digirig-aaaa" not in rec.ran


def test_a_slots_unit_left_running_is_stopped_after_a_restart(st):
    # oasis-state restarted: nothing remembers starting it, and no service owns it.
    system = FakeSystemd({"oasis-cat@3.service": "active", "oasis-tnc-cat@3.service": "active"})
    run(Reconciler(st, lambda e: None, system, Clock()))
    stops = [c for c in system.calls if c[0] == "stop"]
    assert stops == [("stop", "oasis-tnc-cat@3.service"), ("stop", "oasis-cat@3.service")]         # chain first

def test_an_unplugged_device_stops_its_service_and_keeps_the_connection(st, adsb):
    system = FakeSystemd()
    rec = Reconciler(st, lambda e: None, system, Clock())
    st.call("assign", {"device": adsb, "port": "rx", "route": ["adsb"]}, "oasis-web")
    run(rec)
    st.presence[adsb] = False
    events = run(rec)
    assert system.calls[-1] == ("stop", "dump1090-fa.service")
    stop = next(e for e in events if e["topic"] == "service.stop")
    assert (stop["data"]["why"], stop["level"]) == ("no_device", "warning")
    assert devices.feeder(st.conn, "adsb") == (adsb, "rx")


def test_a_failed_start_says_why_and_station_reads_retrying(st, adsb):
    system = FakeSystemd(fail={"dump1090-fa.service"})
    clock = Clock()
    rec = Reconciler(st, lambda e: None, system, clock)
    st.call("assign", {"device": adsb, "port": "rx", "route": ["adsb"]}, "oasis-web")
    events = run(rec)
    start = next(e for e in events if e["topic"] == "service.start")
    assert start["level"] == "warning" and "Job failed" in start["data"]["error"]
    clock.now += 125
    events = run(rec)                                               # the 2-minute retry
    assert [c for c in system.calls if c == ("start", "dump1090-fa.service")] == [("start", "dump1090-fa.service")] * 2
    adsb_row = next(r for r in st.retained["hardware.services"]["data"] if r["id"] == "adsb")
    assert adsb_row["state"] == "retrying" and adsb_row["phase"]["attempts"] == 2


def test_gpsd_is_never_touched(st):
    db.record_installed(st.conn, "gps", __version__)
    system = FakeSystemd()
    run(Reconciler(st, lambda e: None, system, Clock()))
    assert not any("gpsd" in c[1] or "chrony" in c[1] for c in system.calls)


def test_start_from_the_web_marks_this_boot(st):
    st.call("set_intent", {"service": "aprs", "running": True}, "oasis-web")
    assert devices.started_boots(st.conn)["aprs"] == st.boot_id
    st.call("set_intent", {"service": "winlink", "running": True}, "some-tool")      # not an operator
    assert "winlink" not in devices.started_boots(st.conn)


def test_a_service_that_exits_with_its_device_still_says_it_stopped(st, adsb):
    # dump1090-fa bails out when its dongle goes, a second before the absence
    # arrives: nothing is left to stop, and the stop is still history.
    system = FakeSystemd()
    rec = Reconciler(st, lambda e: None, system, Clock())
    st.call("assign", {"device": adsb, "port": "rx", "route": ["adsb"]}, "oasis-web")
    run(rec)
    system.units["dump1090-fa.service"] = "failed"          # it exited by itself
    st.presence[adsb] = False
    events = run(rec)
    stops = [e["data"] for e in events if e["topic"] == "service.stop"]
    assert stops == [{"service": "adsb", "base": False, "why": "no_device", "by": "itself"}]
    assert not [c for c in system.calls if c[0] == "stop"]  # nothing to stop
    assert not [e for e in run(rec) if e["topic"] == "service.stop"]   # said once


def test_a_plugins_job_holds_its_services_then_they_start_at_once(st, adsb):
    # Reinstalling ADS-B stops dump1090-fa and deletes its configure helper:
    # that is the job working, not a failure (.46, 2026-10-02: an error and a
    # 2-minute wait for nothing).
    system = FakeSystemd()
    clock = Clock()
    rec = Reconciler(st, lambda e: None, system, clock)
    st.call("assign", {"device": adsb, "port": "rx", "route": ["adsb"]}, "oasis-web")
    run(rec)
    st.call("plugins.busy", {"feature": "adsb"}, "oasis-web")
    system.units["dump1090-fa.service"] = "inactive"           # the job stopped it
    system.calls.clear()
    for _ in range(4):
        clock.now += 5
        assert not [e for e in run(rec) if e["topic"].startswith("service.")]
    assert system.calls == []
    st.call("plugins.done", {"feature": "adsb"}, "oasis-web")
    events = run(rec)
    assert ("start", "dump1090-fa.service") in system.calls        # at once, no ladder step to wait out
    assert next(e for e in events if e["topic"] == "service.start")["data"]["attempt"] == 1


def test_a_job_never_recorded_stops_holding(st, adsb, monkeypatch):
    from oasis.state import reconciler as rmod
    system = FakeSystemd()
    rec = Reconciler(st, lambda e: None, system, Clock())
    st.call("assign", {"device": adsb, "port": "rx", "route": ["adsb"]}, "oasis-web")
    st.call("plugins.busy", {"feature": "adsb"}, "oasis-web")
    st.busy["adsb"] -= rmod.BUSY_MAX_S + 1                          # its worker died
    run(rec)
    assert ("start", "dump1090-fa.service") in system.calls


def test_something_kept_running_is_up_only_when_every_unit_is(st, adsb):
    db.record_installed(st.conn, "traffic", __version__)
    # The traffic pair: the bus up, its sources dead, read as running (.46).
    system = FakeSystemd({"oasis-traffic.service": "active", "oasis-traffic-sources.service": "inactive",
                          "dump1090-fa.service": "active"})
    clock = Clock()
    rec = Reconciler(st, lambda e: None, system, clock)
    for _ in range(4):
        run(rec)
        clock.now += 5
    assert ("start", "oasis-traffic-sources.service") in system.calls


def test_new_device_settings_reach_a_running_service_once(st, adsb):
    system = FakeSystemd()
    rec = Reconciler(st, lambda e: None, system, Clock())
    mine = lambda: [c for c in system.calls if "dump1090-fa.service" in c or c[:2] == ("helper", "adsb-configure")]
    st.call("assign", {"device": adsb, "port": "rx", "route": ["adsb"]}, "oasis-web")
    run(rec)
    run(rec)
    assert [c[0] for c in mine()] == ["helper", "start"]            # running, settings unchanged: left alone
    st.call("set_params", {"device": adsb, "params": {"gain": "38.6"}}, "oasis-web")
    events = run(rec)
    helper, restart = mine()[2:]
    assert helper[:2] == ("helper", "adsb-configure") and '"38.6"' in helper[helper.index("--params") + 1]
    assert restart == ("restart", "dump1090-fa.service")
    start = next(e for e in events if e["topic"] == "service.start")
    assert start["data"]["why"] == "settings" and start["level"] == "info"
    run(rec)
    assert len(mine()) == 4                                         # once


def test_an_options_service_is_configured_with_its_parents_helper(st):
    # FEED belongs to the option aprs.feed, whose manifest lists its services by name;
    # the helper lives in aprs's. Reading it from the option crashed every pass (.46, 2026-10-05).
    for f in ("aprs", "aprs.feed"):
        db.record_installed(st.conn, f, __version__)
    sdr = devices.seen(st.conn, "rtl-sdr", "00000042")
    st.presence[sdr] = True
    system = FakeSystemd()
    rec = Reconciler(st, lambda e: None, system, Clock())
    st.call("assign", {"device": sdr, "port": "rx", "route": ["feed"]}, "oasis-web")
    run(rec)
    assert system.calls[0][:2] == ("helper", "aprs-feed-configure")
    assert ("start", "oasis-aprs-feed.service") in system.calls


def test_a_service_named_like_its_plugin_is_kept_apart_from_what_the_plugin_keeps_running(st):
    # satellites keeps oasis-satpredict running and runs the service satellites
    # (oasis-satellites): one id for both restarted the two every look (.46, 2026-10-11).
    for f in ("satellites", "satellites.listen"):
        db.record_installed(st.conn, f, __version__)
    sdr = devices.seen(st.conn, "rtl-sdr", "00000042")
    st.presence[sdr] = True
    system = FakeSystemd()
    rec = Reconciler(st, lambda e: None, system, Clock())
    st.call("assign", {"device": sdr, "port": "rx", "route": ["satellites"]}, "oasis-web")
    run(rec)
    assert ("start", "oasis-satpredict.service") in system.calls
    assert ("start", "oasis-satellites.service") in system.calls
    system.calls.clear()
    for _ in range(3):
        run(rec)
    assert system.calls == []                                       # both running: left alone


def test_winlink_moved_to_the_other_draws_port_stops_the_old_chain_and_restarts_pat(st):
    # .46, 2026-10-07: moved left to right, the new chain was started beside the old
    # one and Pat, already running, kept dialling drw0: a start does nothing to it.
    for f in ("winlink", "ax25"):
        db.record_installed(st.conn, f, __version__)
    devices.seen(st.conn, "draws")
    st.presence["draws-audio"] = True
    system = FakeSystemd()
    rec = Reconciler(st, lambda e: None, system, Clock())
    st.call("assign", {"device": "draws-audio", "port": "left", "route": ["winlink"]}, "oasis-web")
    run(rec)
    assert ("restart", "oasis-kissattach@0.service") in system.calls        # a chain starts by restart: Pat may be up
    system.calls.clear()
    st.call("assign", {"device": "draws-audio", "port": "right", "route": ["winlink"]}, "oasis-web")
    events = run(rec)
    acts = [c for c in system.calls if c[0] != "helper"]
    assert acts[:2] == [("stop", "oasis-kissattach@0.service"), ("stop", "oasis-kissbridge@0.service")]
    assert ("restart", "pat.service") in acts and ("restart", "oasis-kissattach@1.service") in acts
    helper = next(c for c in system.calls if c[0] == "helper")
    assert '"drw1"' in helper[helper.index("--chain") + 1] and helper[helper.index("--ports") + 1] == "drw1"
    assert next(e for e in events if e["topic"] == "service.start")["data"]["why"] == "settings"
    system.calls.clear()
    run(rec)
    assert [c for c in system.calls if c[0] != "helper"] == []      # once


def _gateway_provider(monkeypatch, tmp_path, callsign="N0CALL-10"):
    """winlink-gw run by a plugin that declares the port's callsign (the rmsgw plugin's shape)."""
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    (tmp_path / "rmsgw").mkdir(exist_ok=True)
    (tmp_path / "rmsgw" / "settings.json").write_text(json.dumps({"callsign": callsign}))
    real = features.service_providers

    def providers():
        out = dict(real())
        out["winlink-gw"] = {"plugin": "rmsgw", "units": ["oasis-rmsgw"], "page": None, "flow": None, "panel": None,
                             "configure": "rmsgw-configure", "settings": None, "chain": True,
                             "ax25_callsign": {"file": "rmsgw/settings.json", "key": "callsign"}}
        return out
    monkeypatch.setattr(features, "service_providers", providers)


def _shared_port(st, monkeypatch, tmp_path):
    _gateway_provider(monkeypatch, tmp_path)
    for f in ("winlink", "ax25", "rmsgw"):
        db.record_installed(st.conn, f, __version__)
    devices.seen(st.conn, "draws")
    st.presence["draws-audio"] = True
    system = FakeSystemd()
    rec = Reconciler(st, lambda e: None, system, Clock())
    st.call("assign", {"device": "draws-audio", "port": "left", "route": ["winlink", "winlink-gw"]}, "oasis-web")
    run(rec)
    return system, rec


def test_a_port_shared_with_the_gateway_carries_the_gateways_callsign(st, monkeypatch, tmp_path):
    system, _ = _shared_port(st, monkeypatch, tmp_path)
    helpers = [c for c in system.calls if c[0] == "helper"]
    assert {h[1] for h in helpers} == {"ax25-configure", "rmsgw-configure"}
    for h in helpers:                                                   # Pat's helper too: one line per port
        assert h[h.index("--callsign") + 1] == "N0CALL-10"


def test_two_services_starting_on_one_chain_restart_it_once_chain_first(st, monkeypatch, tmp_path):
    system, _ = _shared_port(st, monkeypatch, tmp_path)
    acts = [c for c in system.calls if c[0] != "helper"]
    assert acts.count(("restart", "oasis-kissattach@0.service")) == 1
    assert acts.index(("restart", "oasis-kissattach@0.service")) < acts.index(("restart", "oasis-rmsgw.service"))
    assert acts.index(("restart", "oasis-kissattach@0.service")) < acts.index(("restart", "pat.service"))


def test_restarting_a_shared_chain_restarts_the_other_service_on_it(st, monkeypatch, tmp_path):
    system, rec = _shared_port(st, monkeypatch, tmp_path)
    system.calls.clear()
    rec.settings["winlink-gw"] = "before"                               # the gateway's settings moved under it
    events = run(rec)
    acts = [c for c in system.calls if c[0] != "helper"]
    assert acts.count(("restart", "oasis-kissattach@0.service")) == 1
    assert ("restart", "pat.service") in acts                           # Pat was on the port that went away
    assert ("restart", "oasis-rmsgw.service") in acts
    co = [e for e in events if e["topic"] == "service.start" and e["data"].get("why") == "cotenant"]
    assert [e["data"]["service"] for e in co] == ["winlink"]
    system.calls.clear()
    run(rec)
    assert [c for c in system.calls if c[0] != "helper"] == []          # once


def test_axports_is_told_which_ports_are_in_use(st, monkeypatch, tmp_path):
    system, rec = _shared_port(st, monkeypatch, tmp_path)
    for h in [c for c in system.calls if c[0] == "helper"]:
        assert h[h.index("--ports") + 1] == "drw0"


def test_a_chain_service_unassigned_stops_its_chain_too(st, monkeypatch, tmp_path):
    # .46, 2026-10-08: the gateway was taken off drw0; only its own units stopped, drw0's
    # bridge and kissattach kept running, and the next restart of the TNC restarted them
    # with no axports line ("kissattach@0 failed"). (Pat runs alone: unassigned, it is moved.)
    _gateway_provider(monkeypatch, tmp_path)
    for f in ("ax25", "rmsgw"):
        db.record_installed(st.conn, f, __version__)
    devices.seen(st.conn, "draws")
    st.presence["draws-audio"] = True
    system = FakeSystemd()
    rec = Reconciler(st, lambda e: None, system, Clock())
    st.call("assign", {"device": "draws-audio", "port": "left", "route": ["winlink-gw"]}, "oasis-web")
    run(rec)
    system.calls.clear()
    st.call("unassign", {"device": "draws-audio", "port": "left"}, "oasis-web")
    run(rec)
    stops = [c[1] for c in system.calls if c[0] == "stop"]
    assert stops[0] == "oasis-rmsgw.service"
    assert {"oasis-kissattach@0.service", "oasis-kissbridge@0.service", "oasis-tnc-draws.service"} <= set(stops)
    assert stops.index("oasis-kissattach@0.service") < stops.index("oasis-tnc-draws.service")
    system.calls.clear()
    run(rec)
    assert [c for c in system.calls if c[0] != "helper"] == []          # once


def test_the_facts_diag_reads_cover_every_service_and_what_is_kept_running(st):
    # Not installed, nothing connected: still a row each, so DIAG can say "nothing to run".
    rec = Reconciler(st, lambda e: None, FakeSystemd(), Clock())
    facts = {f["key"]: f for f in rec.facts()}
    assert facts["adsb"]["installed"] is False and facts["adsb"]["helper"] is None and facts["adsb"]["ladder"] is None
    assert "keep:webssh" not in facts
    db.record_installed(st.conn, "webssh", __version__)
    db.record_installed(st.conn, "adsb", __version__)
    system = FakeSystemd(fail={"oasis-webssh.service"})
    rec = Reconciler(st, lambda e: None, system, Clock())
    run(rec)
    facts = {f["key"]: f for f in rec.facts()}
    kept = facts["keep:webssh"]
    assert (kept["id"], kept["base"], kept["units"]) == ("webssh", True, ["oasis-webssh.service"])
    assert kept["ladder"] == {"attempts": 1, "confirming": False, "next_s": 120}       # tried once, the next in 2 minutes
    adsb = facts["adsb"]
    assert adsb["installed"] is True and adsb["feeder"] is None and adsb["measures"] is True
    assert adsb["units"] == ["dump1090-fa.service"] and adsb["files"] == {"/etc/default/dump1090-fa": "dump1090-fa.service"}


def test_the_facts_of_a_radio_chain_name_its_units_files_and_what_the_helper_was_handed(st):
    for f in ("winlink", "ax25"):
        db.record_installed(st.conn, f, __version__)
    devices.seen(st.conn, "draws")
    st.presence["draws-audio"] = True
    system = FakeSystemd()
    rec = Reconciler(st, lambda e: None, system, Clock())
    st.call("assign", {"device": "draws-audio", "port": "left", "route": ["winlink"]}, "oasis-web")
    run(rec)
    fact = next(f for f in rec.facts() if f["key"] == "winlink")
    assert fact["chain"] is True and fact["started"] is True and fact["feeder"] == {"device": "draws-audio", "port": "left"}
    assert fact["chain_units"] == ["oasis-tnc-draws.service", "oasis-kissbridge@0.service", "oasis-kissattach@0.service"]
    assert fact["units"][0] == "pat.service" and set(fact["chain_units"]) < set(fact["units"])
    assert fact["files"]["~/.config/pat/config.json"] == "pat.service"
    assert fact["files"]["/etc/ax25/axports"] == "oasis-kissattach@0.service"
    assert fact["files"]["/run/oasis-ax25/drw0.device"] == "oasis-kissattach@0.service"
    assert fact["helper"]["name"] == "ax25-configure" and "--chain" in fact["helper"]["args"]
    # The root helper is handed the chain as before: DIAG's file list never reaches it.
    handed = next(c for c in system.calls if c[0] == "helper")
    assert "files" not in json.loads(handed[handed.index("--chain") + 1])


def _update(st, feature, on=True):
    return st.call("plugins.update", {"feature": feature, "on": on}, "oasis-worker")[0]


def _end(st, feature):
    """The job's end: its worker releases the hold, then its record ends the job hold."""
    _update(st, feature, on=False)
    st.call("plugins.done", {"feature": feature}, "oasis-state")


def test_an_updating_features_service_is_stopped_though_its_job_holds_it(st, adsb):
    system = FakeSystemd()
    clock = Clock()
    rec = Reconciler(st, lambda e: None, system, clock)
    st.call("assign", {"device": adsb, "port": "rx", "route": ["adsb"]}, "oasis-web")
    run(rec)
    st.call("plugins.busy", {"feature": "adsb"}, "oasis-web")
    assert _update(st, "adsb")["down"] is False
    system.calls.clear()
    events = run(rec)
    assert [c for c in system.calls if c[0] != "helper"] == [("stop", "dump1090-fa.service")]
    stop = next(e for e in events if e["topic"] == "service.stop")
    assert (stop["data"]["why"], stop["level"]) == ("updating", "warning")
    assert _update(st, "adsb")["down"] is False                     # not looked since the stop
    clock.now += 1
    run(rec)
    assert _update(st, "adsb")["down"] is True
    row = next(r for r in st.retained["hardware.services"]["data"] if r["id"] == "adsb")
    assert row["state"] == "updating"


def test_nothing_starts_while_updating_then_it_starts_at_once_when_recorded(st, adsb):
    system = FakeSystemd()
    clock = Clock()
    rec = Reconciler(st, lambda e: None, system, clock)
    st.call("plugins.busy", {"feature": "adsb"}, "oasis-web")
    _update(st, "adsb")
    st.call("assign", {"device": adsb, "port": "rx", "route": ["adsb"]}, "oasis-web")
    for _ in range(4):
        clock.now += 5
        run(rec)
    assert system.calls == []
    _end(st, "adsb")
    events = run(rec)
    assert ("start", "dump1090-fa.service") in system.calls
    assert next(e for e in events if e["topic"] == "service.start")["data"]["attempt"] == 1


def test_a_service_the_operator_stopped_stays_stopped_after_its_update(st, adsb):
    system = FakeSystemd()
    rec = Reconciler(st, lambda e: None, system, Clock())
    st.call("assign", {"device": adsb, "port": "rx", "route": ["adsb"]}, "oasis-web")
    st.call("set_intent", {"service": "adsb", "running": False}, "oasis-web")
    _update(st, "adsb")
    run(rec)
    _end(st, "adsb")
    run(rec)
    assert not [c for c in system.calls if c[0] == "start"]


def test_a_transmitting_service_no_operator_started_this_boot_comes_back_paused(st, adsb, monkeypatch):
    from oasis.common import hardware
    real = hardware.services()
    monkeypatch.setattr(hardware, "services", lambda: {**real, "adsb": {**real["adsb"], "transmits": True}})
    st.call("assign", {"device": adsb, "port": "rx", "route": ["adsb"]}, "oasis-web")
    devices.mark_started(st.conn, ["adsb"], "boot-before")
    system = FakeSystemd()
    rec = Reconciler(st, lambda e: None, system, Clock())
    _update(st, "adsb")
    run(rec)
    _end(st, "adsb")
    run(rec)
    assert not [c for c in system.calls if c[0] in ("start", "restart")]
    row = next(r for r in st.retained["hardware.services"]["data"] if r["id"] == "adsb")
    assert row["state"] == "paused"


def test_what_an_updating_option_keeps_running_is_stopped(st):
    # receiver.dmr is an option: not in manifests(), so its oasis-dmr was not even held by its own job.
    for f in ("receiver", "receiver.dmr"):
        db.record_installed(st.conn, f, __version__)
    system = FakeSystemd({"oasis-dmr.service": "active"})
    rec = Reconciler(st, lambda e: None, system, Clock())
    run(rec)
    st.call("plugins.busy", {"feature": "receiver.dmr"}, "oasis-web")
    _update(st, "receiver.dmr")
    events = run(rec)
    assert ("stop", "oasis-dmr.service") in system.calls
    assert next(e for e in events if e["topic"] == "service.stop")["data"] == {
        "service": "receiver.dmr", "base": True, "why": "updating"}
    run(rec)
    assert _update(st, "receiver.dmr")["down"] is True


def test_a_service_on_a_chain_of_the_updating_feature_stops_with_its_chain(st):
    for f in ("winlink", "ax25"):
        db.record_installed(st.conn, f, __version__)
    devices.seen(st.conn, "draws")
    st.presence["draws-audio"] = True
    system = FakeSystemd()
    rec = Reconciler(st, lambda e: None, system, Clock())
    st.call("assign", {"device": "draws-audio", "port": "left", "route": ["winlink"]}, "oasis-web")
    run(rec)
    system.calls.clear()
    _update(st, "ax25")
    events = run(rec)
    stops = {c[1] for c in system.calls if c[0] == "stop"}
    assert {"pat.service", "oasis-tnc-draws.service", "oasis-kissbridge@0.service", "oasis-kissattach@0.service"} <= stops
    assert next(e for e in events if e["topic"] == "service.stop")["data"]["why"] == "updating"
    run(rec)
    assert _update(st, "ax25")["down"] is True


def test_a_shared_chain_kept_by_a_service_not_updating_does_not_keep_the_feature_up(st, monkeypatch, tmp_path):
    # Winlink updating, the gateway on its port is not: the chain is the gateway's to keep.
    system, rec = _shared_port(st, monkeypatch, tmp_path)
    _update(st, "winlink")
    run(rec)
    assert system.units["pat.service"] == "inactive"
    for unit in ("oasis-tnc-draws.service", "oasis-kissbridge@0.service", "oasis-kissattach@0.service"):
        system.units[unit] = "active"                               # the gateway brought it back
    run(rec)
    assert _update(st, "winlink")["down"] is True


def test_a_feature_with_nothing_to_stop_is_down_at_once(st):
    rec = Reconciler(st, lambda e: None, FakeSystemd(), Clock())
    _update(st, "bluetooth")
    run(rec)
    assert _update(st, "bluetooth")["down"] is True


def test_a_stale_record_of_the_same_feature_does_not_end_its_update(st, adsb):
    # An update may queue behind a refresh of the same feature: that job's record is not the update's.
    system = FakeSystemd()
    rec = Reconciler(st, lambda e: None, system, Clock())
    st.call("assign", {"device": adsb, "port": "rx", "route": ["adsb"]}, "oasis-web")
    run(rec)
    _update(st, "adsb")
    run(rec)
    st.call("plugins.done", {"feature": "adsb"}, "oasis-state")
    system.calls.clear()
    for _ in range(3):
        run(rec)
    assert system.calls == [] and st.updating_now("adsb")


def test_nothing_starts_after_the_update_while_safety_holds_the_station(st, adsb):
    system = FakeSystemd()
    rec = Reconciler(st, lambda e: None, system, Clock())
    st.call("assign", {"device": adsb, "port": "rx", "route": ["adsb"]}, "oasis-web")
    run(rec)
    _update(st, "adsb")
    run(rec)
    st.relay("safety.status", {"mode": "tripped"}, "oasis-safety")
    _end(st, "adsb")
    system.calls.clear()
    for _ in range(3):
        run(rec)
    assert not [c for c in system.calls if c[0] in ("start", "restart")]


def _no_false_failure(events, service):
    return not [e for e in events if e["topic"] == "service.failed" and e["data"]["service"] == service]


CHAIN = ("oasis-tnc-draws.service", "oasis-kissbridge@0.service", "oasis-kissattach@0.service")


def test_updating_the_gateway_leaves_winlinks_chain_and_pat_running(st, monkeypatch, tmp_path):
    system, rec = _shared_port(st, monkeypatch, tmp_path)
    clock = rec.clock
    system.calls.clear()
    _update(st, "rmsgw")
    events = []
    for _ in range(5):
        clock.now += 5
        events += run(rec)
    acts = [c for c in system.calls if c[0] != "helper"]
    assert acts == [("stop", "oasis-rmsgw.service")]
    assert all(system.units[u] == "active" for u in (*CHAIN, "pat.service"))
    assert _no_false_failure(events, "winlink")
    assert _update(st, "rmsgw")["down"] is True


def test_updating_winlink_leaves_the_gateway_and_the_shared_chain_running(st, monkeypatch, tmp_path):
    system, rec = _shared_port(st, monkeypatch, tmp_path)
    clock = rec.clock
    system.calls.clear()
    _update(st, "winlink")
    events = []
    for _ in range(5):
        clock.now += 5
        events += run(rec)
    acts = [c for c in system.calls if c[0] != "helper"]
    assert acts == [("stop", "pat.service")]
    assert all(system.units[u] == "active" for u in (*CHAIN, "oasis-rmsgw.service"))
    assert _no_false_failure(events, "winlink-gw")
    assert _update(st, "winlink")["down"] is True


def test_updating_the_chains_plugin_stops_both_services_on_it(st, monkeypatch, tmp_path):
    system, rec = _shared_port(st, monkeypatch, tmp_path)
    system.calls.clear()
    _update(st, "ax25")
    run(rec)
    stops = {c[1] for c in system.calls if c[0] == "stop"}
    assert {*CHAIN, "pat.service", "oasis-rmsgw.service"} <= stops
    run(rec)
    assert _update(st, "ax25")["down"] is True


def test_a_co_tenant_restarting_the_chain_never_restarts_an_updating_service(st, monkeypatch, tmp_path):
    system, rec = _shared_port(st, monkeypatch, tmp_path)
    _update(st, "winlink")
    system.units["pat.service"] = "active"                          # as if not stopped yet this look
    system.calls.clear()
    rec.items, rec.acted = rec.supervised({"winlink"}), set()          # a new look, the gateway first
    gw = next(i for i in rec.items if i["id"] == "winlink-gw")
    events = asyncio.run(rec._cotenants(gw))
    assert events == [] and ("restart", "pat.service") not in system.calls


# -- an RT-950's cable: one link, Winlink's chain and APRS RADIO on it -----------------------

def _cable(st):
    for f in ("winlink", "ax25", "aprs", "aprs.kiss", "traffic"):
        db.record_installed(st.conn, f, __version__)
    cable = devices.seen(st.conn, "usb-serial", "3-2")
    devices.set_params(st.conn, cable, {"tnc": "ferrite"})
    st.presence[cable] = True
    system = FakeSystemd()
    rec = Reconciler(st, lambda e: None, system, Clock())
    st.call("assign", {"device": cable, "port": "kiss", "route": ["winlink", "aprs-kiss"]}, "oasis-web")
    run(rec)
    assert {u: system.units.get(u) for u in LINKED} == dict.fromkeys(LINKED, "active")
    return system, rec


LINKED = ("pat.service", "oasis-serkiss.service", "oasis-serkiss-attach.service", "oasis-aprs-kiss.service")


@pytest.mark.parametrize("stopped,left", [
    ("winlink", {"oasis-serkiss.service", "oasis-aprs-kiss.service"}),
    ("aprs-kiss", {"oasis-serkiss.service", "oasis-serkiss-attach.service", "pat.service"})])
def test_stopping_one_of_the_two_leaves_the_link_to_the_other(st, stopped, left):
    system, rec = _cable(st)
    st.call("set_intent", {"service": stopped, "running": False}, "oasis-web")
    run(rec)
    assert {u for u in LINKED if system.units[u] == "active"} == left
    other = "aprs-kiss" if stopped == "winlink" else "winlink"
    st.call("set_intent", {"service": other, "running": False}, "oasis-web")
    run(rec)
    assert not [u for u in LINKED if system.units[u] == "active"]


def test_starting_aprs_again_does_not_cut_winlinks_link(st):
    system, rec = _cable(st)
    st.call("set_intent", {"service": "aprs-kiss", "running": False}, "oasis-web")
    run(rec)
    system.calls.clear()
    st.call("set_intent", {"service": "aprs-kiss", "running": True}, "oasis-web")
    run(rec)
    assert ("restart", "oasis-serkiss.service") not in system.calls and system.units["oasis-aprs-kiss.service"] == "active"


def test_an_update_of_ax25_holds_aprs_radio_on_its_link_too(st):
    system, rec = _cable(st)
    _update(st, "ax25")
    run(rec)
    assert system.units["oasis-serkiss.service"] == "inactive" and system.units["oasis-aprs-kiss.service"] == "inactive"
    run(rec)
    assert _update(st, "ax25")["down"] is True
