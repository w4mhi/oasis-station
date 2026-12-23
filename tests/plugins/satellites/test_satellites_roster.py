"""The satellite roster (plugins/satellites/roster.py): SatNOGS and CelesTrak
merged into what this station can use, old oasis's rules kept."""
import json

from oasis.plugins.satellites import roster

ISS = ("ISS (ZARYA)",
       "1 25544U 98067A   08264.51782528 -.00002182  00000-0 -11606-4 0  2927",
       "2 25544  51.6416 247.4627 0006703 130.5360 325.0288 15.72125391563537")
AO7 = ("OSCAR 7",
       "1 07530U 74089B   26278.26412103 -.00000040  00000+0  37435-4 0  9997",
       "2 07530 101.9911 292.6591 0011944 281.6714 141.1733 12.53699853374310")
QO100 = ("ES'HAIL 2",
         "1 43700U 18090A   23001.50000000  .00000134  00000+0  00000+0 0  9990",
         "2 43700   0.0149 266.4651 0001795 309.4196 137.8270  1.00271698 15000")
DEAD = ("DEADSAT",
        "1 99999U 00000A   26278.00000000  .00000000  00000+0  00000+0 0  9990",
        "2 99999  98.0000   0.0000 0010000   0.0000   0.0000 14.50000000 10000")


def tle_text(*sats):
    return "\n".join(line for sat in sats for line in sat) + "\n"


SATS = [
    {"norad_cat_id": 25544, "name": "ISS", "names": "ZARYA", "status": "alive", "sat_id": "XSKZ"},
    {"norad_cat_id": 7530, "name": "OSCAR 7", "names": "AO-7, AMSAT OSCAR 7", "status": "alive", "sat_id": "HHSS"},
    {"norad_cat_id": 43700, "name": "QO-100", "names": "", "status": "alive", "sat_id": "QOQO"},
    {"norad_cat_id": 99999, "name": "DEADSAT", "names": "", "status": "re-entered", "sat_id": "DDDD"},
    {"norad_cat_id": None, "name": "NO NORAD", "status": "alive"},
]


def tx(norad, mode, down, *, kind="Transmitter", status="active", up=None, desc=""):
    return {"norad_cat_id": norad, "mode": mode, "type": kind, "status": status, "description": desc,
            "downlink_low": down, "downlink_high": None, "uplink_low": up, "uplink_high": None, "invert": False}


TXS = [
    tx(25544, "FM", 145_800_000, kind="Transceiver", up=145_990_000, desc="FM voice repeater"),
    tx(25544, "FM", 145_800_000, desc="SSTV"),                      # same key: one downlink, its uplink kept
    tx(25544, "AFSK", 145_825_000, desc="APRS digipeater"),
    tx(25544, "FM", 2_400_000_000),                                 # beyond the RTL-SDR: dropped
    tx(7530, "CW", 145_977_500),
    tx(7530, "USB", 29_400_000, kind="Transponder", up=145_850_000),  # 10 m: out of the usable bands
    tx(43700, "USB", 739_000_000, kind="Transponder"),
    tx(99999, "FM", 145_900_000),
    tx(25544, "BPSK", 437_800_000, status="inactive"),
]


def built():
    return roster.build(SATS, TXS, tle_text(ISS, AO7, QO100, DEAD), built_at="2026-10-07T00:00:00Z")


def test_tles_are_keyed_by_their_catalogue_number():
    tles = roster.parse_tles("\n\n" + tle_text(ISS, AO7) + "garbage\n1 short\n")
    assert set(tles) == {25544, 7530} and tles[7530][0] == "OSCAR 7"


def test_the_orbit_class_comes_from_the_elements():
    assert roster.orbit_class(ISS[2]) == "LEO" and roster.orbit_class(QO100[2]) == "GEO"
    assert roster.orbit_class("2 nonsense") is None


def test_the_operators_name_for_a_bird_is_its_amateur_designator():
    assert roster.designator("OSCAR 7", "AO-7, AMSAT OSCAR 7") == "AO-7"
    assert roster.designator("AO-73", "AO-73, FUNCUBE-1") is None          # already the name
    assert roster.designator("FOX", "AO-95Fox-1Cliff") == "AO-95"
    assert roster.designator("X", "") is None


def test_the_roster_keeps_what_this_station_can_use():
    doc = built()
    by = {s["norad"]: s for s in doc["satellites"]}
    assert set(by) == {25544, 7530}                     # GEO dropped, the dead bird dropped
    iss = by[25544]
    assert iss["labels"] == ["VOICE", "FM", "APRS", "SSTV", "CREWED"]
    assert iss["downlinks"] == [
        {"mode": "FM", "freq_mhz": 145.8, "uplink_mhz": 145.99},
        {"mode": "AFSK", "freq_mhz": 145.825, "uplink_mhz": None}]
    ao7 = by[7530]
    assert ao7["designator"] == "AO-7" and ao7["orbit"] == "LEO" and ao7["status"] == "alive"
    assert ao7["downlinks"] == [{"mode": "CW", "freq_mhz": 145.9775, "uplink_mhz": None}]   # 10 m left out
    assert "LINEAR" in ao7["labels"]                    # a transponder is linear, wherever it is
    assert ao7["l1"] == AO7[1] and ao7["l2"] == AO7[2]
    assert doc["built_at"] == "2026-10-07T00:00:00Z" and doc["count"] == 2


def test_a_bird_with_only_telemetry_it_cannot_demodulate_is_not_carried():
    sats = [{"norad_cat_id": 7530, "name": "OSCAR 7", "names": "", "status": "alive"}]
    doc = roster.build(sats, [tx(7530, "BPSK", 145_970_000)], tle_text(AO7))
    assert doc["satellites"] == []
    doc = roster.build(sats, [tx(7530, "LRPT", 137_100_000)], tle_text(AO7))   # planned: kept, a weather bird
    assert doc["satellites"][0]["labels"] == ["WEATHER"]


def test_the_epoch_and_the_age_of_the_elements():
    import datetime
    want = datetime.datetime(2008, 1, 1, tzinfo=datetime.timezone.utc).timestamp() + 263.51782528 * 86400
    assert abs(roster.epoch(ISS[1]) - want) < 0.01                 # 2008, day 264.517...
    doc = {"satellites": [{"l1": ISS[1]}, {"l1": AO7[1]}]}
    assert roster.newest_epoch(doc) == roster.epoch(AO7[1])


def test_saved_and_read_back_whole(tmp_path):
    path = tmp_path / "roster.json"
    roster.save(built(), path)
    assert roster.load(path)["count"] == 2
    assert roster.load(tmp_path / "missing.json") is None
    (tmp_path / "bad.json").write_text("{")
    assert roster.load(tmp_path / "bad.json") is None
    assert json.loads(path.read_text())["satellites"][0]["norad"] in (25544, 7530)
