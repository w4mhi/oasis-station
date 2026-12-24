"""The hardware catalogue: it loads clean, and every rule refuses its mistake."""
import copy

import pytest

from oasis.common import hardware


def doc():
    return copy.deepcopy(hardware.catalogue())


def test_the_shipped_catalogue_is_sound():
    assert hardware.check(hardware.catalogue()) == []


def test_kind_to_service_table():
    # Old oasis's table, carried over; GPS kinds are new; satellites on DRAWS
    # only on the right port, and on the Pluto (2026-10-11).
    assert hardware.kinds_for("adsb") == ["rtl-sdr"]
    assert hardware.kinds_for("receiver") == ["rtl-sdr", "pluto"]
    assert hardware.kinds_for("nwr") == ["rtl-sdr", "pluto"]
    assert hardware.kinds_for("satellites") == ["rtl-sdr", "pluto", "draws-audio", "digirig", "digirig-lite", "ic-705"]
    assert hardware.kinds_for("winlink") == ["draws-audio", "dra-pi", "digirig", "digirig-lite", "ic-705", "usb-serial", "bt-kiss"]
    assert hardware.kinds_for("winlink-gw") == ["draws-audio", "dra-pi", "digirig", "digirig-lite", "ic-705"]
    # APRS from an SDR is the feed into GrayWolf; APRS itself is a radio interface's.
    assert hardware.kinds_for("feed") == ["rtl-sdr", "pluto"]
    assert set(hardware.kinds_for("aprs")) == {"draws-audio", "dra-pi", "digirig", "digirig-lite"}
    assert hardware.kinds_for("aprs-kiss") == ["usb-serial", "bt-kiss"]       # a KISS radio: its own link into GrayWolf
    assert hardware.kinds_for("gpsd") == ["gps-draws", "ic-705", "gps-usb", "gps-l76x"]


def test_the_ic705_audio_needs_its_cat():
    assert hardware.with_port("ic-705", "audio") == "cat"
    assert hardware.with_port("ic-705", "cat") is None and hardware.with_port("draws-audio", "left") is None
    assert hardware.with_port("digirig", "audio", {"rig": 0}) is None             # an HT: no CAT
    assert hardware.with_port("digirig", "audio", {"rig": 3060}) == "cat"


def test_the_ic705_ports_are_its_own_ttys():
    assert hardware.usb_interfaces("ic-705") == {"cat": "00", "gps": "02"}
    assert hardware.kinds()["ic-705"]["params"]["rig"]["default"] == 3085      # plugged in, CAT needs no setup
    assert hardware.routes("ic-705") == [("cat", ("cat",), None), ("audio", ("winlink",), None), ("audio", ("winlink-gw",), None),
                                         ("audio", ("winlink", "winlink-gw"), None), ("audio", ("satellites",), None),
                                         ("gps", ("gpsd",), None)]
    assert hardware.chain("ic-705", "audio") == {
        "plugin": "cat", "units": ["oasis-tnc-cat@0", "oasis-cat-kiss@0", "oasis-cat-attach@0"], "ax25_port": "cat0",
        "files": {"~/.config/direwolf/oasis-cat-0.conf": "oasis-tnc-cat@0", "/etc/ax25/axports": "oasis-cat-attach@0",
                  "/run/oasis-ax25/cat0.device": "oasis-cat-attach@0"}}
    assert hardware.transmits("cat") is False                   # receive-only: the reconciler may restart it


def test_satellites_only_on_the_draws_right_port():
    ports = {port for port, names, _ in hardware.routes("draws-audio") if "satellites" in names}
    assert ports == {"right"}


def test_winlink_and_the_gateway_alone_or_as_one_route():
    left = [names for port, names, _ in hardware.routes("draws-audio") if port == "left"]
    assert ("winlink",) in left and ("winlink-gw",) in left and ("winlink", "winlink-gw") in left


def test_connecting_the_gateway_where_pat_is_shares_the_port():
    assert hardware.route_for("draws-audio", "left", None, "winlink-gw") == ["winlink-gw"]
    assert hardware.route_for("draws-audio", "left", ["winlink"], "winlink-gw") == ["winlink", "winlink-gw"]
    assert hardware.route_for("draws-audio", "left", ["aprs"], "winlink") == ["winlink"]        # APRS gives way
    assert hardware.route_for("bt-kiss", "kiss", ["winlink"], "winlink-gw") is None              # no gateway there
    assert hardware.route_for("rtl-sdr", "rx", None, "winlink") is None


def test_transmit_follows_the_route():
    assert hardware.transmits("feed") is False
    assert hardware.transmits("aprs") is True
    assert hardware.transmits("winlink") is True
    assert hardware.transmits("nwr") is False


def test_what_a_device_still_needs():
    assert hardware.owes("rtl-sdr") == ["antenna"]
    assert hardware.owes("digirig") == ["radio", "antenna"]
    # A TH-D75 is the radio; a Mobilinkd is a TNC that still needs one.
    assert hardware.owes("bt-kiss", "th-d75") == []
    assert hardware.owes("bt-kiss", "mobilinkd") == ["radio", "antenna"]


@pytest.mark.parametrize("mutate, expected", [
    (lambda d: d["kinds"]["rtl-sdr"]["ports"][0]["routes"].append({"service": "fax"}), "unknown service 'fax'"),
    (lambda d: d["kinds"]["rtl-sdr"]["ports"][0]["routes"].append({"service": "adsb"}), "route adsb offered twice"),
    (lambda d: d["kinds"]["rtl-sdr"].__setitem__("family", "toaster"), "unknown family"),
    (lambda d: d["kinds"]["rtl-sdr"].__setitem__("id", "rtl-sdr"), "id template must contain {serial}"),
    (lambda d: d["kinds"]["rtl-sdr"]["params"]["ppm"].__setitem__("default", 500), "above its max"),
    (lambda d: d["kinds"]["pluto"]["params"]["gain"].__setitem__("default", "loud"), "does not match its pattern"),
    (lambda d: d["kinds"]["digirig"]["params"]["ptt"].__setitem__("default", "key"), "not one of its choices"),
    (lambda d: d["kinds"]["draws"]["parts"].remove("gps-draws"), "does not list it as a part"),
    (lambda d: d["kinds"]["draws-audio"].__setitem__("detect", {"usb": []}), "detected through its board"),
    (lambda d: d["kinds"]["draws"].__setitem__("conflicts", []), "but draws does not say so"),
    (lambda d: d["kinds"]["gps-usb"].__setitem__("displaced_by", ["gps-moon"]), "unknown kind 'gps-moon'"),
    (lambda d: d["services"]["gpsd"].__setitem__("excludes", ["adsb"]), "automatic service takes every device"),
    (lambda d: d["services"]["gpsd"].__setitem__("automatic", "yes"), "automatic must be true or false"),
    (lambda d: d["services"]["aprs"].__setitem__("transmits", "by-mode"), "aprs needs a mode"),
    (lambda d: d["services"]["aprs"].__setitem__("excludes", []), "excludes aprs, but aprs does not say so"),
    (lambda d: d["services"]["feed"].__setitem__("excludes", ["aprs", "fax"]), "excludes unknown service 'fax'"),
    (lambda d: d["services"]["feed"].__setitem__("into", "fax"), "flows into unknown service 'fax'"),
    (lambda d: d["services"]["aprs"].__setitem__("connect_inside", "yes"), "connect_inside must be true or false"),
    (lambda d: d["services"]["adsb"].__setitem__("runs", "dump1090-fa"), "runs must be a list of unit names"),
    (lambda d: d["services"]["adsb"].__setitem__("page", "/adsb/"), "page must be true or false"),
    (lambda d: d["kinds"]["rtl-sdr"]["ports"][0]["routes"][0].__setitem__("mode", "rx"), "adsb takes no mode"),
    (lambda d: d["services"]["nwr"].__setitem__("transmits", "sometimes"), "transmits must be"),
    (lambda d: d["kinds"]["pluto"].pop("detect"), "kind pluto: no detect"),
    (lambda d: d["kinds"]["pluto"]["detect"].__setitem__("telepathy", {}), "neither core's nor its plugin's"),
    # Another plugin's method: the Pluto's plugin does not bring Bluetooth.
    (lambda d: d["kinds"]["pluto"]["detect"].__setitem__("bluetooth", {}), "neither core's nor its plugin's"),
    (lambda d: d["kinds"]["bt-kiss"].__setitem__("plugin", "no_such_plugin"), "no plugin named"),
    (lambda d: d["kinds"]["digirig"].__setitem__("identity_from", "hub"), "identity_from must name one of"),
    (lambda d: d["kinds"]["ic-705"]["params"]["rig"].__setitem__("editor", "Cat Plugin"), "editor names a panel"),
    (lambda d: d["kinds"]["ic-705"]["params"]["rig"].__setitem__("named", True), "named is true, on a string"),
    (lambda d: d["kinds"]["ic-705"]["ports"][0].__setitem__("usb_interface", "0"), "usb_interface must be two hex digits"),
    (lambda d: d["kinds"]["dra-pi"]["ports"][0].__setitem__("usb_interface", "00"), "on a USB kind"),
    (lambda d: d["kinds"]["ic-705"]["ports"][1].__setitem__("with", "nowhere"), "with must name another of its ports"),
    (lambda d: d["kinds"]["ic-705"]["ports"][1].__setitem__("with", "audio"), "with must name another of its ports"),
])
def test_each_rule_refuses_its_mistake(mutate, expected):
    d = doc()
    mutate(d)
    problems = hardware.check(d)
    assert any(expected in p for p in problems), problems


def test_a_live_setting_restarts_nothing():
    # A DigiRig's RX gain is set at once by oasis-cat: CAT and Winlink keep running.
    spec = hardware.kinds()["digirig"]["params"]["rx_gain"]
    assert (spec["default"], spec["max"], spec["db"], spec["live"]) == (12, 35, [-12, 1], True)     # 0 dB, the CM108's range
    assert hardware.restart_params("digirig", {"rx_gain": 18, "rig": 1022}) == {"rig": 1022}
    assert hardware.restart_params("rtl-sdr", {"gain": "auto"}) == {"gain": "auto"}
