import math

import pytest

from oasis.common import station


def test_every_field_has_a_valid_default():
    for key, spec in station.fields().items():
        assert station.validate(key, spec["default"]) == spec["default"], key


@pytest.mark.parametrize("key,value", [
    ("callsign", "N0CALL"), ("grid", "EM73"), ("grid", "em73xx"), ("grid", ""),
    ("latitude", 33.9), ("units", "metric"), ("aprs_frequency", 144.8), ("aprs_frequency", 145.175),
])
def test_valid_values(key, value):
    assert station.validate(key, value) == value


@pytest.mark.parametrize("key,value", [
    ("callsign", "W4 MHI"), ("grid", "ZZ99"), ("latitude", 91), ("latitude", "33"),
    ("latitude", True), ("latitude", math.nan), ("units", "furlongs"),
    ("aprs_frequency", 2.0), ("aprs_frequency", 146.52), ("aprs_frequency", 145.825),   # not a channel; the ISS
    ("callsign", None), ("nonsense", 1),
])
def test_invalid_values(key, value):
    with pytest.raises(station.InvalidSetting):
        station.validate(key, value)


def test_us_defaults_until_country_packs_exist():
    d = station.defaults()
    assert (d["country"], d["units"], d["aprs_frequency"]) == ("US", "imperial", 144.39)
    assert d["voice"] == "en_GB-jenny_dioco-medium"


def test_the_aprs_frequency_reads_as_its_region():
    spec = station.described("en")["aprs_frequency"]
    assert 144.8 in spec["choices"] and 145.825 not in spec["choices"]
    assert spec["choice_names"][144.8] == "EU 144.800"


def test_the_map_zoom_is_one_of_its_choices_read_as_itself():
    assert station.validate("map_zoom", 12) == 12
    for bad in (4, 15, 10.5, "10"):
        with pytest.raises(station.InvalidSetting):
            station.validate("map_zoom", bad)
    assert station.choice_name("map_zoom", 5) == "5"
