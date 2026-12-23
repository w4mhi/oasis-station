"""Devices and assignments in state.db: the hardware rules, held by the schema
and by common/devices.py, against a real database."""
import sqlite3

import pytest

from oasis.common import db, devices
from oasis.common.devices import DeviceError


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "state.db")
    yield c
    c.close()


def test_first_sight_creates_the_row_with_catalogue_defaults(conn):
    did = devices.seen(conn, "rtl-sdr", "00000003")
    assert did == "rtl-sdr-00000003"
    d = devices.device(conn, did)
    assert (d["kind"], d["identity"], d["enabled"], d["label"]) == ("rtl-sdr", "00000003", True, None)
    assert d["params"] == {"ppm": 0, "gain": "auto", "fir": "0", "vol": 1.0}       # a filter: off decodes nothing (.46)
    assert d["assignments"] == {}


def test_a_replug_keeps_the_row_and_its_assignment(conn):
    did = devices.seen(conn, "rtl-sdr", "00000003")
    devices.assign(conn, did, "rx", "adsb")
    first = devices.device(conn, did)["first_seen_at"]
    assert devices.seen(conn, "rtl-sdr", "00000003") == did
    d = devices.device(conn, did)
    assert d["first_seen_at"] == first
    assert d["assignments"] == {"rx": ["adsb"]}
    assert len(devices.devices(conn)) == 1


def test_a_board_brings_its_parts(conn):
    devices.seen(conn, "draws")
    ids = {d["id"]: d["parent"] for d in devices.devices(conn)}
    assert ids == {"draws": None, "draws-audio": "draws", "gps-draws": "draws"}


def test_a_part_is_never_seen_alone(conn):
    with pytest.raises(DeviceError) as e:
        devices.seen(conn, "gps-draws")
    assert e.value.code == "hardware.part_seen_alone"


def test_a_port_takes_one_route(conn):
    did = devices.seen(conn, "rtl-sdr", "00000003")
    devices.assign(conn, did, "rx", "adsb")
    devices.assign(conn, did, "rx", "nwr")
    assert devices.device(conn, did)["assignments"] == {"rx": ["nwr"]}
    assert devices.feeder(conn, "adsb") is None


def test_a_service_has_one_feeder_and_moves_when_reassigned(conn):
    a = devices.seen(conn, "rtl-sdr", "00000003")
    b = devices.seen(conn, "rtl-sdr", "00000004")
    devices.assign(conn, a, "rx", "adsb")
    released = devices.assign(conn, b, "rx", "adsb")
    assert released == [{"device": a, "port": "rx"}]
    assert devices.feeder(conn, "adsb") == (b, "rx")
    assert devices.device(conn, a)["assignments"] == {}


def test_winlink_and_the_gateway_on_their_own_ports_or_one(conn):
    # Tested on the DRAWS: Pat and the RMS gateway on separate radios, or
    # sharing one. Each has its own feeder either way.
    devices.seen(conn, "draws")
    devices.assign(conn, "draws-audio", "left", "winlink")
    devices.assign(conn, "draws-audio", "right", "winlink-gw")
    assert devices.feeder(conn, "winlink") == ("draws-audio", "left")
    assert devices.feeder(conn, "winlink-gw") == ("draws-audio", "right")
    released = devices.assign(conn, "draws-audio", "left", ["winlink", "winlink-gw"])
    assert released == [{"device": "draws-audio", "port": "right"}]          # the gateway moves to the left radio
    assert devices.device(conn, "draws-audio")["assignments"] == {"left": ["winlink", "winlink-gw"]}


def test_aprs_feed_and_aprs_are_one_or_the_other(conn):
    # GrayWolf takes the SDR feed or a radio interface, never both.
    sdr = devices.seen(conn, "rtl-sdr", "00000003")
    devices.seen(conn, "draws")
    devices.assign(conn, sdr, "rx", "feed")
    released = devices.assign(conn, "draws-audio", "left", "aprs")
    assert released == [{"device": sdr, "port": "rx"}]
    assert devices.feeder(conn, "feed") is None and devices.feeder(conn, "aprs") == ("draws-audio", "left")
    assert devices.assign(conn, sdr, "rx", "feed") == [{"device": "draws-audio", "port": "left"}]
    assert devices.feeder(conn, "aprs") is None


def test_the_schema_itself_refuses_a_second_feeder(conn):
    # The rule holds even for code that bypasses devices.assign().
    a = devices.seen(conn, "rtl-sdr", "00000003")
    b = devices.seen(conn, "rtl-sdr", "00000004")
    devices.assign(conn, a, "rx", "adsb")
    conn.execute("INSERT INTO assignment VALUES (?, 'rx', 'adsb', 'now')", (b,))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO assignment_service (service, device_id, port) VALUES ('adsb', ?, 'rx')", (b,))


def test_co_tenants_are_one_route(conn):
    devices.seen(conn, "draws")
    devices.assign(conn, "draws-audio", "left", ["winlink", "winlink-gw"])
    assert devices.device(conn, "draws-audio")["assignments"] == {"left": ["winlink", "winlink-gw"]}
    assert devices.feeder(conn, "winlink") == ("draws-audio", "left")
    assert devices.feeder(conn, "winlink-gw") == ("draws-audio", "left")


@pytest.mark.parametrize("kind, identity, port, route", [
    ("rtl-sdr", "1", "rx", "winlink"),                      # an SDR cannot send mail
    ("draws", None, "left", "satellites"),                  # satellites: right port only
    ("bt-kiss", "00:11:22:AA:BB:CC", "kiss", "winlink-gw"),  # a Bluetooth TNC is no gateway
])
def test_a_route_the_catalogue_does_not_offer_is_refused(conn, kind, identity, port, route):
    did = devices.seen(conn, kind, identity)
    if kind == "draws":
        did = "draws-audio"
    with pytest.raises(DeviceError) as e:
        devices.assign(conn, did, port, route)
    assert e.value.code == "hardware.no_such_route"


def test_an_absent_device_can_be_assigned(conn):
    # Presence is never stored: a row assigned while the dongle is out stays
    # assigned, and works the moment it is plugged in.
    did = devices.seen(conn, "rtl-sdr", "00000003")
    devices.assign(conn, did, "rx", "receiver")
    assert devices.feeder(conn, "receiver") == (did, "rx")


def test_a_displaced_device_gives_up_its_route(conn, displacing):
    sdr = devices.seen(conn, "rtl-sdr", "00000003")
    devices.assign(conn, sdr, "rx", "receiver")
    devices.seen(conn, "pluto")
    d = devices.device(conn, sdr)
    assert (d["enabled"], d["disabled_reason"]) == (False, "displaced:pluto")
    assert devices.feeder(conn, "receiver") == ("pluto", "rx")


def test_re_enabling_a_displaced_device_brings_its_route_back(conn, displacing):
    sdr = devices.seen(conn, "rtl-sdr", "00000003")
    devices.assign(conn, sdr, "rx", "receiver")
    devices.seen(conn, "pluto")
    devices.enable(conn, sdr)
    assert devices.device(conn, sdr)["enabled"] is True
    assert devices.feeder(conn, "receiver") == (sdr, "rx")
    p = devices.device(conn, "pluto")
    assert (p["enabled"], p["disabled_reason"]) == (False, f"displaced:{sdr}")
    # The Pluto being seen again does not take it back: going back was the operator's.
    devices.seen(conn, "pluto")
    assert devices.feeder(conn, "receiver") == (sdr, "rx")


def test_a_disabled_device_cannot_be_assigned(conn, displacing):
    sdr = devices.seen(conn, "rtl-sdr", "00000003")
    devices.seen(conn, "pluto")
    with pytest.raises(DeviceError) as e:
        devices.assign(conn, sdr, "rx", "receiver")
    assert e.value.code == "hardware.device_disabled"


def test_every_gps_feeds_gpsd_on_its_own(conn):
    # gpsd takes every GPS by hotplug and chrony keeps a source for each: a USB
    # GPS beside the DRAWS GPS stays enabled, and nothing connects to gpsd.
    usb = devices.seen(conn, "gps-usb", "1-1.3")
    devices.seen(conn, "draws")
    assert devices.device(conn, usb)["enabled"] is True
    with pytest.raises(DeviceError) as e:
        devices.assign(conn, usb, "nmea", "gpsd")
    assert e.value.code == "hardware.automatic_service"


def test_tidy_undoes_what_the_catalogue_no_longer_allows(conn):
    # .46 before: the USB GPS displaced by the DRAWS GPS, and maybe a GPS connected to gpsd.
    usb = devices.seen(conn, "gps-usb", "1-1.3")
    devices.seen(conn, "draws")
    conn.execute("UPDATE device SET enabled = 0, disabled_reason = 'displaced:gps-draws' WHERE id = ?", (usb,))
    conn.execute("INSERT INTO assignment VALUES ('gps-draws', 'nmea', 'gpsd', 'then')")
    conn.execute("INSERT INTO assignment_service (service, device_id, port) VALUES ('gpsd', 'gps-draws', 'nmea')")
    assert devices.tidy(conn) == ["gps-draws", usb]
    assert devices.device(conn, usb)["enabled"] is True and devices.feeder(conn, "gpsd") is None
    assert devices.tidy(conn) == []                         # nothing left to do


def test_tidy_lets_go_of_a_digirigs_cat_from_before_radio_setup(conn):
    # Its radio was the old "radio" setting, no longer the schema's: rig reads 0, the CAT port waits for SETUP.
    did = devices.seen(conn, "digirig", "3e54")
    devices.set_params(conn, did, {"rig": 3060})
    devices.assign(conn, did, "cat", "cat")
    devices.assign(conn, did, "audio", "winlink")
    conn.execute("UPDATE device SET params = ? WHERE id = ?", ('{"radio": "icom-ic7000", "ptt": "rts"}', did))
    assert devices.tidy(conn) == [did]
    assert devices.feeder(conn, f"cat@{did}") is None
    assert devices.device(conn, did)["assignments"] == {"audio": ["winlink"]}     # the audio stays, as with rig 0


def test_params_are_checked_against_the_catalogue(conn):
    did = devices.seen(conn, "rtl-sdr", "00000003")
    full = {"ppm": -12, "gain": "32.8", "fir": "0", "vol": 1.0}                 # FIR and volume: what FEED ran with
    assert devices.set_params(conn, did, {"ppm": -12, "gain": "32.8"}) == full
    for bad in ({"ppm": 999}, {"ppm": "12"}, {"gain": "loud"}, {"bias": True},
                {"fir": "3x"}, {"fir": 3}, {"vol": 0}, {"vol": 9}, {"vol": "1"}, {"vol": True}):
        with pytest.raises(DeviceError):
            devices.set_params(conn, did, bad)
    assert devices.device(conn, did)["params"] == full
    assert devices.set_params(conn, did, {"fir": "9", "vol": 0.5})["vol"] == 0.5
    assert devices.device(conn, did)["params_set"] == ["fir", "gain", "ppm", "vol"]
    other = devices.seen(conn, "rtl-sdr", "00000004")
    assert devices.device(conn, other)["params_set"] == []                  # all defaults


def test_the_operator_names_a_device(conn):
    did = devices.seen(conn, "rtl-sdr", "00000003")
    devices.set_label(conn, did, "  ADS-B 1090 dongle  ")
    assert devices.device(conn, did)["label"] == "ADS-B 1090 dongle"
    devices.set_label(conn, did, "")
    assert devices.device(conn, did)["label"] is None
    with pytest.raises(DeviceError):
        devices.set_label(conn, did, "x" * 65)


def test_forgetting_a_board_takes_its_parts_and_routes(conn):
    devices.seen(conn, "draws")
    devices.assign(conn, "draws-audio", "right", "satellites")
    devices.forget(conn, "draws")
    assert devices.devices(conn) == []
    assert devices.feeder(conn, "satellites") is None


def test_the_id_comes_from_the_identity(conn):
    assert devices.seen(conn, "bt-kiss", "00:11:22:AA:BB:CC", model="th-d75") == "btkiss-00-11-22-AA-BB-CC"
    assert devices.device(conn, "btkiss-00-11-22-AA-BB-CC")["model"] == "th-d75"
    # A Pluto has no serial and a factory-default MAC: one per station, fixed.
    assert devices.seen(conn, "pluto") == "pluto"


def test_a_renamed_dongle_carries_its_connections_and_settings_to_its_new_serial(conn):
    old = devices.seen(conn, "rtl-sdr", "00000001")
    devices.assign(conn, old, "rx", "adsb")
    devices.set_params(conn, old, {"gain": "38.6", "ppm": 3})
    devices.set_label(conn, old, "roof")
    assert devices.rename_pending(conn, "rtl-sdr", "00000001", "ADSB1090") == old
    assert devices.seen(conn, "rtl-sdr", "00000001") == old          # not replugged yet: still the old one
    new = devices.seen(conn, "rtl-sdr", "ADSB1090")                   # replugged: the new serial
    assert new == "rtl-sdr-ADSB1090" and devices.feeder(conn, "adsb") == (new, "rx")
    row = devices.device(conn, new)
    assert (row["params"]["gain"], row["params"]["ppm"], row["label"]) == ("38.6", 3, "roof")
    assert all(r["id"] != old for r in devices.devices(conn))
    assert devices.rename_pending(conn, "rtl-sdr", "00000009", "X") is None   # no such device: nothing to carry


def test_a_dongles_tuner_is_kept_as_read_and_follows_a_rename(conn):
    # What librtlsdr reported when BENCH held it (a "V4" that was an R820T, .46 2026-10-26).
    did = devices.seen(conn, "rtl-sdr", "00000042")
    assert devices.device(conn, did)["tuner"] is None                 # never read
    devices.set_tuner(conn, did, "  Rafael Micro R820T ")
    assert devices.device(conn, did)["tuner"] == "Rafael Micro R820T"
    devices.seen(conn, "rtl-sdr", "00000042", None)                   # a replug never forgets it
    assert devices.device(conn, did)["tuner"] == "Rafael Micro R820T"
    devices.rename_pending(conn, "rtl-sdr", "00000042", "V40002")
    new = devices.seen(conn, "rtl-sdr", "V40002")
    assert devices.device(conn, new)["tuner"] == "Rafael Micro R820T"   # the same chip under its new serial
    devices.set_tuner(conn, new, "")
    assert devices.device(conn, new)["tuner"] is None
    with pytest.raises(DeviceError):
        devices.set_tuner(conn, "rtl-sdr-NOPE", "x")


def test_a_digirigs_cat_port_waits_for_its_radio_and_goes_when_it_is_unset(conn):
    # A DigiRig is CAT for the radio chosen on it (the IC-7000, .46 2026-10-18).
    did = devices.seen(conn, "digirig", "3e54")
    assert devices.device(conn, did)["params"]["rig"] == 0
    with pytest.raises(DeviceError) as err:
        devices.assign(conn, did, "cat", "cat")
    assert err.value.code == "hardware.port_needs_setup"            # RADIO's SETUP sets it and connects
    assert err.value.values["panel_text"] == "layout.panel.radio"
    devices.set_params(conn, did, {"rig": 3060})
    devices.assign(conn, did, "cat", "cat")
    devices.assign(conn, did, "audio", "winlink")
    assert devices.feeder(conn, f"cat@{did}") == (did, "cat")
    devices.set_params(conn, did, {"rig": 0})                    # no radio: no CAT, the audio stays
    assert devices.feeder(conn, f"cat@{did}") is None
    assert devices.device(conn, did)["assignments"] == {"audio": ["winlink"]}
    with pytest.raises(DeviceError):
        devices.set_params(conn, did, {"radio": "icom-ic7000"})        # the old setting: RADIO SETUP's rig now
    with pytest.raises(DeviceError):
        devices.set_params(conn, did, {"rig": -1})


def test_a_digirig_names_the_radio_chosen_on_it(conn):
    did = devices.seen(conn, "digirig", "3e54")
    assert devices.device(conn, did)["names"] == []
    devices.set_params(conn, did, {"rig": 3060, "rig_name": "Icom IC-7000"})     # RADIO SETUP: Hamlib's name
    assert devices.device(conn, did)["names"] == ["Icom IC-7000"]
    with pytest.raises(DeviceError):
        devices.set_params(conn, did, {"rig_name": "a\nb"})
