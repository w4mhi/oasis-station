"""oasis-state's logic with no sockets: detector events and calls in, rows,
live presence and events out."""
import json

import pytest

from oasis.common import db, devices
from oasis.state.core import CallError, State


@pytest.fixture
def st(tmp_path):
    conn = db.connect(tmp_path / "state.db")
    s = State(conn)
    s.start()
    yield s
    conn.close()


def topics(events):
    return [e["topic"] for e in events]


def device_rows(events):
    return next(e for e in events if e["topic"] == "hardware.devices")["data"]


def logged(st):
    return [(t, json.loads(d)) for t, d in st.conn.execute("SELECT topic, data FROM event ORDER BY id")]


RTL = {"kind": "rtl-sdr", "identity": "00000042", "info": {"usb_port": "3-2"}}
DIGIRIG = {"kind": "digirig", "identity": "3e54e82a", "info": {"usb_port": "3-1", "alsa_card": "Device"}}
DIGIRIG_ID = "digirig-3e54e82a"


def test_a_device_never_seen_before_is_news_even_in_a_snapshot(st):
    # The DRAWS board came up after its reboot and SYSLOG never said so (.46).
    out = st.detect({"event": "snapshot", "present": [RTL]})
    assert topics(out) == ["hardware.present", "hardware.devices", "hardware.services"]
    assert out[0]["data"]["new"] is True
    row = device_rows(out)[0]
    assert (row["id"], row["present"], row["live"]) == ("rtl-sdr-00000042", True, {"usb_port": "3-2"})


def test_a_known_device_after_a_restart_is_not_an_edge(tmp_path):
    # Unknown -> present for a device this station knows: every boot would
    # otherwise log every device.
    conn = db.connect(tmp_path / "state.db")
    State(conn).detect({"event": "snapshot", "present": [RTL]})
    restarted = State(conn)
    restarted.start()
    assert topics(restarted.detect({"event": "snapshot", "present": [RTL]})) == ["hardware.devices", "hardware.services"]
    conn.close()


def test_plug_and_unplug_are_edges_logged_as_history(st):
    st.detect({"event": "snapshot", "present": []})
    out = st.detect({"event": "present", **RTL})
    assert topics(out) == ["hardware.present", "hardware.devices", "hardware.services"]
    assert out[0]["data"]["device"] == "rtl-sdr-00000042"
    out = st.detect({"event": "absent", "kind": "rtl-sdr", "identity": "00000042"})
    assert topics(out) == ["hardware.absent", "hardware.devices", "hardware.services"]
    assert device_rows(out)[0]["present"] is False
    assert [t for t, _ in logged(st)] == ["hardware.present", "hardware.absent"]
    # The row and nothing else remain: an unplugged device keeps its row.
    assert [d["id"] for d in devices.devices(st.conn)] == ["rtl-sdr-00000042"]


def test_an_absence_of_something_never_seen_is_ignored(st):
    st.detect({"event": "snapshot", "present": []})
    assert topics(st.detect({"event": "absent", "kind": "rtl-sdr", "identity": "99"})) == ["hardware.devices", "hardware.services"]


def test_a_reconnecting_detector_snapshot_yields_the_edges_it_missed(st):
    st.detect({"event": "snapshot", "present": [RTL]})
    out = st.detect({"event": "snapshot", "present": [DIGIRIG]})
    assert [(e["topic"], e["data"].get("device")) for e in out if e["topic"] not in ("hardware.devices", "hardware.services")] == [
        ("hardware.present", DIGIRIG_ID), ("hardware.absent", "rtl-sdr-00000042")]   # the Digirig is new
    out = st.detect({"event": "snapshot", "present": [DIGIRIG, RTL]})
    assert [(e["topic"], e["data"].get("device")) for e in out if e["topic"] not in ("hardware.devices", "hardware.services")] == [
        ("hardware.present", "rtl-sdr-00000042")]


def test_when_the_detector_goes_away_presence_is_unknown_not_absent(st):
    st.client("oasis-detect", True)
    st.detect({"event": "snapshot", "present": [RTL]})
    out = st.client("oasis-detect", False)
    devs = next(e for e in out if e["topic"] == "hardware.devices")["data"]
    assert devs[0]["present"] is None
    assert "hardware.absent" not in topics(out)


def test_a_board_and_its_parts_come_and_go_together(st):
    st.detect({"event": "snapshot", "present": []})
    st.detect({"event": "present", "kind": "draws", "identity": None, "info": {"alsa_card": "draws"}})
    assert st.presence == {"draws": True, "draws-audio": True, "gps-draws": True}
    st.detect({"event": "absent", "kind": "draws", "identity": None})
    assert st.presence == {"draws": False, "draws-audio": False, "gps-draws": False}


def test_displacement_on_arrival_is_reported_as_route_events(st, displacing):
    st.detect({"event": "snapshot", "present": [RTL]})
    st.call("assign", {"device": "rtl-sdr-00000042", "port": "rx", "route": ["receiver"]}, "test")
    out = st.detect({"event": "present", "kind": "pluto", "identity": None, "info": {}})
    routes = [(e["topic"], e["data"]["device"]) for e in out if e["topic"].startswith("hardware.a") or
              e["topic"] == "hardware.released"]
    assert routes == [("hardware.released", "rtl-sdr-00000042"), ("hardware.assigned", "pluto")]


def test_calls_change_routes_and_say_so(st):
    st.detect({"event": "snapshot", "present": [RTL]})
    result, out = st.call("assign", {"device": "rtl-sdr-00000042", "port": "rx", "route": ["adsb"]}, "oasis-web")
    assert result == []
    assert topics(out) == ["hardware.assigned", "hardware.devices", "hardware.services"]
    assert out[0]["source"] == "oasis-web"
    assert device_rows(out)[0]["assignments"] == {"rx": ["adsb"]}


def test_a_refused_call_carries_its_code(st):
    st.detect({"event": "snapshot", "present": [RTL]})
    with pytest.raises(devices.DeviceError) as e:
        st.call("assign", {"device": "rtl-sdr-00000042", "port": "rx", "route": ["winlink"]}, "oasis-web")
    assert e.value.code == "hardware.no_such_route"
    with pytest.raises(CallError) as e:
        st.call("reboot", {}, "oasis-web")
    assert e.value.code == "state.unknown_call"
    with pytest.raises(CallError) as e:
        st.call("assign", {"device": "rtl-sdr-00000042"}, "oasis-web")
    assert e.value.code == "state.missing_argument"


def test_reading_devices_changes_nothing(st):
    st.detect({"event": "snapshot", "present": [RTL]})
    seq = st.seq
    result, out = st.call("devices", {}, "oasis-web")
    assert out == [] and st.seq == seq
    assert result[0]["present"] is True


def test_retained_topics_hold_their_latest_value(st):
    st.detect({"event": "snapshot", "present": [RTL]})
    st.client("oasis-detect", True)
    assert set(st.retained) == {"hardware.devices", "hardware.services", "state.clients", "state.plugins"}
    assert st.retained["state.clients"]["data"] == {"local": {"oasis-detect": 1}, "browsers": 0}


def test_duplicates_and_unknown_are_logged(st):
    st.detect({"event": "snapshot", "present": []})
    st.detect({"event": "duplicate", "kind": "rtl-sdr", "identity": "00000001", "ports": ["1-2", "1-3"]})
    st.detect({"event": "unknown", "source": "sysfs", "error": "denied"})
    assert [t for t, _ in logged(st)] == ["hardware.duplicate", "hardware.unknown"]


def test_events_carry_what_names_the_device(st):
    st.detect({"event": "snapshot", "present": []})
    bt = {"kind": "bt-kiss", "identity": "34:81:F4:33:AC:D5", "model": "mobilinkd",
          "info": {"name": "TNC3 Mobilinkd", "channel": 6, "model": "mobilinkd"}}
    present = st.detect({"event": "present", **bt})[0]["data"]
    assert (present["name"], present["model"]) == ("TNC3 Mobilinkd", "mobilinkd")
    absent = st.detect({"event": "absent", "kind": "bt-kiss", "identity": "34:81:F4:33:AC:D5"})[0]["data"]
    assert (absent["name"], absent["model"]) == ("TNC3 Mobilinkd", "mobilinkd")     # still named as it goes


def levels(st):
    return [(t, lv) for t, lv in st.conn.execute("SELECT topic, level FROM event ORDER BY id")]


def test_an_unplug_is_a_warning_only_when_it_costs_a_service(st):
    st.detect({"event": "snapshot", "present": [RTL, {**RTL, "identity": "00000043", "info": {"usb_port": "3-3"}}]})
    st.call("assign", {"device": "rtl-sdr-00000042", "port": "rx", "route": ["adsb"]}, "test")
    spare = st.detect({"event": "absent", "kind": "rtl-sdr", "identity": "00000043"})[0]
    assert (spare["level"], spare["data"]["feeds"]) == ("info", [])
    used = st.detect({"event": "absent", "kind": "rtl-sdr", "identity": "00000042"})[0]
    assert (used["level"], used["data"]["feeds"]) == ("warning", ["adsb"])


def test_a_board_unplugged_warns_for_its_parts_services(st):
    st.detect({"event": "snapshot", "present": [{"kind": "draws", "identity": None, "info": {}}]})
    st.call("assign", {"device": "draws-audio", "port": "right", "route": ["satellites"]}, "test")
    ev = st.detect({"event": "absent", "kind": "draws", "identity": None})[0]
    assert (ev["level"], ev["data"]["feeds"]) == ("warning", ["satellites"])


def test_levels_by_consequence_and_they_are_logged(st):
    st.client("oasis-detect", True)
    st.detect({"event": "snapshot", "present": []})
    st.detect({"event": "present", **RTL})
    st.detect({"event": "duplicate", "kind": "rtl-sdr", "identity": "00000001", "ports": ["1-2", "1-3"]})
    st.detect({"event": "unknown", "source": "sysfs", "error": "denied"})
    st.client("oasis-detect", False)
    st.client("oasis-web", True)
    st.client("oasis-web", False)                                      # any process leaving
    assert levels(st) == [("state.client", "info"), ("hardware.present", "info"),
                          ("hardware.duplicate", "warning"), ("hardware.unknown", "warning"),
                          ("state.client", "warning"), ("state.client", "info"), ("state.client", "warning")]


def test_a_second_cable_is_a_link_change_not_a_second_arrival(st):
    st.detect({"event": "snapshot", "present": []})
    eth = {"kind": "pluto", "identity": None, "info": {"address": "169.254.2.35", "links": ["ethernet"]}}
    arrive = st.detect({"event": "present", **eth})
    assert topics(arrive) == ["hardware.present", "hardware.devices", "hardware.services"]
    both = st.detect({"event": "present", **dict(eth, info={"address": "169.254.2.35", "links": ["ethernet", "usb"]})})
    assert topics(both) == ["hardware.links", "hardware.devices", "hardware.services"]
    assert (both[0]["data"]["links"], both[0]["data"]["before"]) == (["ethernet", "usb"], ["ethernet"])
    moved = st.detect({"event": "present", **dict(eth, info={"address": "192.168.2.1", "links": ["ethernet", "usb"]})})
    assert topics(moved) == ["hardware.devices", "hardware.services"]            # a new address only: no line in SYSLOG


def test_a_board_fitted_then_enabled_across_a_reboot(tmp_path):
    conn = db.connect(tmp_path / "state.db")
    st = State(conn)
    st.start()
    fitted = {"kind": "draws", "identity": None, "info": {"hat": "Digital Radio Amateur Work Station", "enabled": False}}
    out = st.detect({"event": "snapshot", "present": [fitted]})
    present = [e for e in out if e["topic"] == "hardware.present"]
    assert present[0]["data"]["info"]["enabled"] is False and present[0]["data"]["new"] is True
    rows = {r["id"]: r["present"] for r in device_rows(out)}
    assert rows["draws"] is True and rows["draws-audio"] is False and rows["gps-draws"] is False
    # The reboot: everything restarts, presence unknown; the board is up now.
    st = State(conn)
    st.start()
    up = {"kind": "draws", "identity": None, "info": {"hat": "Digital Radio Amateur Work Station", "enabled": True,
                                                      "alsa_card": "draws", "alsa_index": 2}}
    out = st.detect({"event": "snapshot", "present": [up]})
    assert [e["data"].get("enabled_now") for e in out if e["topic"] == "hardware.present"] == [True]
    rows = {r["id"]: r["present"] for r in device_rows(out)}
    assert rows["draws-audio"] is True and rows["gps-draws"] is True
    st = State(conn)                          # the next boot says nothing new
    st.start()
    assert [e for e in st.detect({"event": "snapshot", "present": [up]}) if e["topic"] == "hardware.present"] == []
    conn.close()


def test_a_known_board_says_its_state_once_when_the_history_never_did(tmp_path):
    # .46: the DRAWS row existed, enabled, with nothing ever logged about it.
    conn = db.connect(tmp_path / "state.db")
    devices.seen(conn, "draws")
    up = {"kind": "draws", "identity": None, "info": {"enabled": True, "alsa_card": "draws"}}
    st = State(conn)
    st.start()
    out = [e for e in st.detect({"event": "snapshot", "present": [up]}) if e["topic"] == "hardware.present"]
    assert [e["data"].get("enabled_now") for e in out] == [True]
    st = State(conn)
    st.start()
    fitted = dict(up, info={"enabled": False})          # the plugin removed, rebooted
    out = [e for e in st.detect({"event": "snapshot", "present": [fitted]}) if e["topic"] == "hardware.present"]
    assert [e["data"]["info"]["enabled"] for e in out] == [False]
    conn.close()


def test_start_and_stop_are_history(st):
    result, out = st.call("set_intent", {"service": "adsb", "running": False}, "oasis-web")
    assert result == {"service": "adsb", "running": False}
    assert topics(out) == ["hardware.intent", "hardware.devices", "hardware.services"]
    assert ("hardware.intent", {"service": "adsb", "running": False}) in logged(st)
    adsb = next(r for r in out[-1]["data"] if r["id"] == "adsb")
    assert adsb["running"] is False


def test_a_settings_change_is_history_and_a_new_device_picture(tmp_path):
    from oasis.common import db, devices
    from oasis.state.core import State
    conn = db.connect(tmp_path / "state.db")
    st = State(conn)
    st.start()
    sdr = devices.seen(conn, "rtl-sdr", "00000042")
    result, events = st.call("set_params", {"device": sdr, "params": {"gain": "38.6"}}, "oasis-web")
    topics = [e["topic"] for e in events]
    assert "hardware.params" in topics and "hardware.devices" in topics
    ev = next(e for e in events if e["topic"] == "hardware.params")
    assert ev["logged"] and ev["data"]["changed"] == {"gain": "38.6"} and result["gain"] == "38.6"
    import pytest
    with pytest.raises(devices.DeviceError):                    # not one of the tuner's steps
        st.call("set_params", {"device": sdr, "params": {"gain": "38"}}, "oasis-web")
    pluto = devices.seen(conn, "pluto")
    with pytest.raises(devices.DeviceError):
        st.call("set_params", {"device": pluto, "params": {"gain": "38.6"}}, "oasis-web")
    st.call("set_params", {"device": pluto, "params": {"gain": "40"}}, "oasis-web")
    conn.close()


def test_a_reboot_needed_carries_this_boot_and_the_operators_reboot_is_logged(st):
    data, _ = st.call("reboot_needed", {"feature": "draws"}, "oasis-web")
    assert data == {"feature": "draws", "boot": st.boot_id}
    st.call("reboot_asked", {"by": "op"}, "oasis-web")
    assert logged(st)[-1] == ("state.reboot", {"by": "op"})


def test_rename_holds_the_services_a_dongle_feeds(st, monkeypatch):
    from oasis.common import features
    real = features.service_providers()
    monkeypatch.setattr(features, "service_providers",
                        lambda: {**real, "adsb": {"plugin": "adsb", "units": ["dump1090-fa"], "page": None}})
    monkeypatch.setattr(db, "installed_components", lambda conn, host=None: {"adsb": "x"})
    st.detect({"event": "snapshot", "present": [RTL]})
    dev = devices.device_id("rtl-sdr", "00000042")
    st.call("assign", {"device": dev, "port": "rx", "route": ["adsb"]}, "oasis-web")
    st.units["dump1090-fa"] = "ACTIVE"
    out, _ = st.call("device.hold", {"device": dev, "on": True}, "oasis-web")
    assert out == {"services": ["adsb"], "down": False} and st.renaming_now(dev)
    st.units["dump1090-fa"] = "STOPPED"
    assert st.call("device.hold", {"device": dev, "on": True}, "oasis-web")[0]["down"] is True
    st.call("device.hold", {"device": dev, "on": False}, "oasis-web")
    assert not st.renaming_now(dev)


def test_rename_holds_the_sdr_feed_and_never_waits_on_aprs_through_it(st, monkeypatch):
    # .46, 2026-10-17: GrayWolf (APRS) is fed through the feed, runs alone and never stops:
    # waiting on it, the APRS dongle could not be renamed.
    from oasis.common import features
    real = features.service_providers()
    monkeypatch.setattr(features, "service_providers", lambda: {**real,
                        "feed": {"plugin": "aprs", "units": ["oasis-aprs-feed"], "page": None},
                        "aprs": {"plugin": "aprs", "units": ["graywolf"], "page": None}})
    monkeypatch.setattr(db, "installed_components", lambda conn, host=None: {"aprs": "x"})
    st.detect({"event": "snapshot", "present": [RTL]})
    dev = devices.device_id("rtl-sdr", "00000042")
    st.call("assign", {"device": dev, "port": "rx", "route": ["feed"]}, "oasis-web")
    st.units.update({"oasis-aprs-feed": "STOPPED", "graywolf": "ACTIVE"})
    assert st.call("device.hold", {"device": dev, "on": True}, "oasis-web")[0] == {"services": ["feed"], "down": True}


def test_the_sampler_and_the_reconciler_never_republish_each_others_units(st):
    # The sampler reads the service plugins' units, the reconciler every unit it
    # supervises (Web SSH too); one replacing the other's map republished
    # hardware.services, which woke the reconciler, twice every sample (.46, 2026-10-22).
    st.units_seen({"oasis-webssh.service": "ACTIVE", "oasis-receiver.service": "ACTIVE"})
    assert "hardware.services" not in topics(st.system_status({"service_units": {"oasis-receiver.service": "ACTIVE"}}))
    assert st.units_seen({"oasis-webssh.service": "ACTIVE"}) == []
    assert "hardware.services" in topics(st.system_status({"service_units": {"oasis-receiver.service": "STOPPED"}}))
