"""configuration/core/channels.json: "aprs" (Setup's APRS frequency, BENCH's TUNE) and
"user" (the points the antenna sweep marks)."""
import re

from oasis.common import channels as C


def test_every_entry_is_well_formed_and_a_country_is_in_one_at_most():
    seen = set()
    for ch in C.aprs():
        assert re.fullmatch(r"[A-Z]{2,4}( - [A-Z]{2})*", ch["code"]) and 144.0 <= ch["mhz"] <= 148.0, ch
        for cc in ch["countries"]:
            assert re.fullmatch(r"[A-Z]{2}", cc) and cc not in seen, (ch["code"], cc)
            seen.add(cc)
    assert len({c["code"] for c in C.aprs()}) == len(C.aprs())


def test_the_station_country_comes_first():
    assert [c["code"] for c in C.ordered("RO")][:2] == ["EU", "US - CA"]
    assert C.ordered("US")[0]["code"] == "US - CA"
    assert C.ordered("XX")[0]["code"] == "US - CA"                      # no entry: the list as it is


def test_setup_offers_the_regions_and_never_the_iss():
    assert 144.39 in C.setup_choices() and 144.8 in C.setup_choices()
    assert 145.825 not in C.setup_choices()
    assert C.listen_only_hz() == {145_825_000}


def test_a_frequency_reads_as_its_code():
    assert C.name(144.8) == "EU 144.800"
    assert C.name(144.64) == "JP · CN 144.640"                     # one frequency, two regions
    assert C.name(146.52) == "146.520"
    assert C.name(144.39) == "US - CA 144.390"
    assert C.setup_choices().count(144.64) == 1


def test_a_country_names_its_region():
    assert (C.region("RO"), C.region("US"), C.region("XX")) == ("EU", "US - CA", None)


def test_every_user_point_is_well_formed():
    for p in C._doc()["user"]:
        assert p["name"] and p["mhz"] > 0 and p["bw_khz"] > 0, p
        assert p["countries"] == "*" or all(re.fullmatch(r"[A-Z]{2}", c) for c in p["countries"]), p


def test_the_points_are_the_countrys_inside_the_range():
    two = C.points("US", 144_000_000, 148_000_000)
    assert [(m["name"], m["hz"]) for m in two] == [("SSB call", 144_200_000), ("ISS", 145_825_000), ("FM call", 146_520_000)]
    assert [m["hz"] for m in C.points("RO", 144_000_000, 148_000_000)] == [144_300_000, 145_500_000, 145_825_000]
    assert [m["name"] for m in C.points("US", 162_375_000, 162_575_000)] == ["WX2", "WX4", "WX5", "WX3", "WX6", "WX7", "WX1"]
    assert C.points("RO", 162_375_000, 162_575_000) == []               # NWR is US and Canada
    assert C.points("AU", 1_089_000_000, 1_091_000_000) == [{"hz": 1_090_000_000, "name": "1090", "bw_hz": 1_000_000}]


def test_calibrations_references_are_the_countrys_and_well_formed():
    for r in C._doc()["references"]:
        assert r["name"] and 24 <= r["mhz"] <= 6000 and 0.3 <= r["bw_khz"] <= 25, r
    us = C.references("US")
    assert [r["name"] for r in us] == [f"NWR {n}" for n in ["WX2", "WX4", "WX5", "WX3", "WX6", "WX7", "WX1"]] and us[-1] == {"name": "NWR WX1", "hz": 162_550_000, "bw_hz": 12_000}
    assert C.references("RO") == []                                     # typed on the page
