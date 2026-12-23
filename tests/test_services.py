"""STATION's view of the hardware services (common/services.py): what feeds
each one, whether the operator wants it running, and one state word."""
import pytest

from oasis.common import db, devices, features, services


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "state.db")
    yield c
    c.close()


def by_id(rows):
    return {r["id"]: r for r in rows}


def test_a_service_no_installed_plugin_runs_is_not_installed(conn):
    rows = by_id(services.picture(conn, {}, set(), {}))
    assert rows["adsb"]["state"] == "not_installed" and rows["adsb"]["installed"] is False
    assert rows["gpsd"]["plugin"] == "gps" and rows["gpsd"]["units"] == ["gpsd", "chrony"]


def test_gpsd_running_with_nothing_connected_is_active(conn):
    # gpsd takes any GPS by hotplug: NO DEVICE would contradict the station.
    rows = by_id(services.picture(conn, {}, {"gps"}, {"gpsd": "ACTIVE"}))
    assert rows["gpsd"]["state"] == "active" and rows["gpsd"]["feeder"] is None
    rows = by_id(services.picture(conn, {}, {"gps"}, {"gpsd": "STOPPED"}))
    assert rows["gpsd"]["state"] == "no_device"


@pytest.fixture
def adsb_plugin(monkeypatch):
    """ADS-B as if its plugin existed and were installed (it is next)."""
    real = features.service_providers()
    monkeypatch.setattr(features, "service_providers",
                        lambda: {**real, "adsb": {"plugin": "adsb", "units": ["dump1090-fa"], "page": "/plugins/adsb/"}})


def test_connect_means_run_and_stop_is_kept(conn, adsb_plugin):
    sdr = devices.seen(conn, "rtl-sdr", "00000003")
    devices.set_intent(conn, "adsb", False)
    devices.assign(conn, sdr, "rx", "adsb")                    # connecting starts it again
    assert devices.intents(conn)["adsb"] is True
    devices.set_intent(conn, "adsb", False)
    rows = by_id(services.picture(conn, {sdr: True}, {"adsb"}, {"dump1090-fa": "STOPPED"}))
    assert rows["adsb"]["state"] == "stopped" and rows["adsb"]["running"] is False
    rows = by_id(services.picture(conn, {sdr: True}, {"adsb"}, {"dump1090-fa": "ACTIVE"}))
    assert rows["adsb"]["state"] == "stopped"                 # running against the operator's STOP is not ACTIVE


def test_a_gone_device_keeps_its_connection_and_reads_no_device(conn, adsb_plugin):
    sdr = devices.seen(conn, "rtl-sdr", "00000003")
    devices.assign(conn, sdr, "rx", "adsb")
    rows = by_id(services.picture(conn, {sdr: False}, {"adsb"}, {"dump1090-fa": "STOPPED"}))
    assert rows["adsb"]["state"] == "no_device" and rows["adsb"]["feeder"] == {"device": sdr, "port": "rx"}


def test_gpsd_lists_every_receiver_that_feeds_it(conn):
    usb = devices.seen(conn, "gps-usb", "1-1.3")
    devices.seen(conn, "draws")
    rows = by_id(services.picture(conn, {usb: True, "gps-draws": False}, {"gps"}, {"gpsd": "ACTIVE"}))
    gpsd = rows["gpsd"]
    assert gpsd["automatic"] is True and gpsd["state"] == "active"
    assert gpsd["feeders"] == [{"device": "gps-draws", "port": "nmea", "present": False},
                               {"device": usb, "port": "nmea", "present": True}]


def test_aprs_is_fed_through_the_sdr_feed(conn):
    sdr = devices.seen(conn, "rtl-sdr", "00000003")
    devices.assign(conn, sdr, "rx", "feed")
    rows = by_id(services.picture(conn, {sdr: True}, set(), {}))
    assert rows["aprs"]["feeder"] == {"device": sdr, "port": "rx"} and rows["aprs"]["via"] == "feed"
    assert rows["aprs"]["connect_inside"] is True and rows["feed"]["into"] == "aprs"


def test_an_unknown_service_has_no_intent(conn):
    with pytest.raises(devices.DeviceError):
        devices.set_intent(conn, "fax", True)


def test_one_plugin_per_service(monkeypatch):
    two = {"a": {"id": "a", "services": {"adsb": {"units": ["x"]}}},
           "b": {"id": "b", "services": {"adsb": {"units": ["y"]}}}}
    monkeypatch.setattr(features, "manifests", lambda: two)
    with pytest.raises(ValueError, match="run by both"):
        features.service_providers()


def test_a_service_not_installed_still_shows_what_it_will_run(conn):
    # The whole picture: the catalogue's chain until a plugin says its own.
    rows = by_id(services.picture(conn, {}, set(), {}))
    assert (rows["satellites"]["units"], rows["satellites"]["page"]) == (["oasis-satellites"], True)
    assert (rows["adsb"]["units"], rows["adsb"]["page"], rows["adsb"]["panel"]) == (["dump1090-fa"], False, "traffic")
    assert (rows["aprs"]["units"], rows["winlink-gw"]["page"]) == (["graywolf"], False)
    assert rows["feed"]["units"] == ["oasis-aprs-feed"] and rows["feed"]["into"] == "aprs"


def test_grayWolf_runs_with_nothing_connected():
    from oasis.common import reconcile
    w = reconcile.want({"id": "aprs", "supervised": True, "units": ["graywolf.service"], "feeder": None,
                        "transmits": True, "unattended": True, "runs_alone": True, "running": True}, boot_id="b")
    assert w.run is True                                   # APRS-IS, and the web UI it is configured in
    w = reconcile.want({"id": "aprs", "supervised": True, "units": ["graywolf.service"], "feeder": None,
                        "runs_alone": True, "running": False}, boot_id="b")
    assert w.why == "stopped"


def test_aprs_without_a_device_is_not_no_device(conn):
    rows = by_id(services.picture(conn, {}, {"aprs"}, {"graywolf": "ACTIVE"}))
    assert rows["aprs"]["state"] in ("active", "not_installed")


def test_winlink_on_the_ic705_names_the_cat_it_waits_for(conn):
    radio = devices.seen(conn, "ic-705", "12345678")
    devices.assign(conn, radio, "audio", "winlink")
    rows = by_id(services.picture(conn, {radio: True}, {"winlink", "cat"}, {"pat": "STOPPED", "oasis-cat@0": "ACTIVE"}))
    assert rows["winlink"]["needs"] == {"service": "cat@12345678", "up": False}         # CAT not connected
    devices.assign(conn, radio, "cat", "cat")
    rows = by_id(services.picture(conn, {radio: True}, {"winlink", "cat"}, {"pat": "STOPPED", "oasis-cat@0": "ACTIVE"}))
    assert rows["winlink"]["needs"] == {"service": "cat@12345678", "up": True}
    rows = by_id(services.picture(conn, {radio: True}, {"winlink", "cat"}, {"pat": "STOPPED", "oasis-cat@0": "STOPPED"}))
    assert rows["winlink"]["needs"] == {"service": "cat@12345678", "up": False}
    rows = by_id(services.picture(conn, {radio: True}, {"winlink", "cat"}, {"pat": "STOPPED"}))
    assert rows["winlink"]["needs"] == {"service": "cat@12345678", "up": None}          # not asked yet
    rows = by_id(services.picture(conn, {radio: True}, {"winlink", "cat"}, {}, {"winlink": {"phase": "waiting"}}))
    assert rows["winlink"]["state"] == "waiting" and rows["cat@12345678"]["needs"] is None



def test_winlink_on_a_digirig_with_no_radio_waits_for_nothing_and_keeps_its_own_slot(conn):
    # An HT on audio cables: no CAT to wait for; its chain is numbered past the CAT radio's.
    radio = devices.seen(conn, "ic-705", "12345678")
    devices.assign(conn, radio, "cat", "cat")
    ht = devices.seen(conn, "digirig", "aaaa")
    devices.assign(conn, ht, "audio", "winlink")
    rows = by_id(services.picture(conn, {ht: True}, {"winlink", "cat"}, {"pat": "STOPPED"}))
    assert rows["winlink"]["needs"] is None
    assert rows["winlink"]["chain"]["units"] == ["oasis-tnc-cat@1", "oasis-cat-kiss@1", "oasis-cat-attach@1"]
    assert rows["winlink"]["chain"]["ax25_port"] == "cat1" and devices.slot_of(conn, ht) == 1
    devices.set_params(conn, ht, {"rig": 3060})              # a radio chosen: its CAT is needed
    rows = by_id(services.picture(conn, {ht: True}, {"winlink", "cat"}, {"pat": "STOPPED"}))
    assert rows["winlink"]["needs"] == {"service": "cat@digirig-aaaa", "up": False}
    devices.assign(conn, ht, "cat", "cat")
    assert devices.feeder(conn, "cat@digirig-aaaa") == (ht, "cat") and devices.slot_of(conn, ht) == 1   # the same slot


def test_a_radio_chain_connected_before_slots_gets_one_at_start(conn):
    ht = devices.seen(conn, "digirig", "aaaa")
    devices.assign(conn, ht, "audio", "winlink")
    conn.execute("UPDATE assignment_service SET slot = NULL")
    assert devices.slot_of(conn, ht) is None
    assert devices.tidy(conn) == [ht] and devices.slot_of(conn, ht) == 0
    sdr = devices.seen(conn, "rtl-sdr", "00000003")
    devices.assign(conn, sdr, "rx", "adsb")
    assert devices.slot_of(conn, sdr) is None                           # no chain, no slot


def test_cat_runs_once_per_radio_each_in_its_own_slot(conn):
    a = devices.seen(conn, "ic-705", "11111111")
    b = devices.seen(conn, "ic-705", "22222222")
    rows = by_id(services.picture(conn, {}, {"cat"}, {}))
    assert rows["cat"]["placeholder"] and rows["cat"]["state"] == "no_device"      # nothing connected: one row
    devices.assign(conn, a, "cat", "cat")
    devices.assign(conn, b, "cat", "cat")
    rows = by_id(services.picture(conn, {a: True, b: True}, {"cat"}, {"oasis-cat@1": "ACTIVE"}))
    assert "cat" not in rows and devices.feeder(conn, "cat@11111111") == (a, "cat")       # neither moved
    assert (rows["cat@11111111"]["slot"], rows["cat@22222222"]["slot"]) == (0, 1)
    assert rows["cat@22222222"]["units"] == ["oasis-cat@1", "oasis-rigctld@1"] and rows["cat@22222222"]["of"] == "cat"
    assert rows["cat@22222222"]["state"] == "active" and rows["cat@11111111"]["state"] == "unknown"
    devices.set_intent(conn, "cat@11111111", False)                                   # STOP one radio
    rows = by_id(services.picture(conn, {a: True, b: True}, {"cat"}, {"oasis-cat@0": "STOPPED", "oasis-cat@1": "ACTIVE"}))
    assert rows["cat@11111111"]["state"] == "stopped" and rows["cat@22222222"]["state"] == "active"
    devices.unassign(conn, a, "cat")
    c = devices.seen(conn, "ic-705", "33333333")
    devices.assign(conn, c, "cat", "cat")
    assert conn.execute("SELECT slot FROM assignment_service WHERE service = 'cat@33333333'").fetchone()[0] == 0   # the freed slot


def test_a_per_device_intent_needs_a_per_device_service(conn):
    import pytest
    from oasis.common.devices import DeviceError
    with pytest.raises(DeviceError):
        devices.set_intent(conn, "adsb@x", False)
    assert devices.set_intent(conn, "cat@x", False) == {"service": "cat@x", "running": False}
