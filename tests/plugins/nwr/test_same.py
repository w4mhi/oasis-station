"""SAME headers, their times and their names (plugins/nwr/same.py), against
the US pack's table."""
import calendar
import json
from pathlib import Path

import pytest

from oasis.common import features
from oasis.plugins.nwr import same

TABLE = json.loads(features.paths.config("us", "same.json").read_text())
LINE = "EAS: ZCZC-WXR-TOR-053033-053061+0045-2751530-KSEW/NWS-"


def test_a_header_parses_with_or_without_multimon_ngs_prefix():
    p = same.parse(LINE)
    assert p == {"org": "WXR", "event": "TOR", "areas": ["053033", "053061"], "purge": "0045",
                 "issued": "2751530", "station": "KSEW/NWS", "raw": LINE[5:]}
    assert same.parse(LINE[5:]) == p
    assert same.parse("EAS: NNNN") is None and same.parse("") is None


def test_the_test_header_is_one_the_parser_reads():
    now = calendar.timegm((2026, 10, 2, 18, 5, 0))
    p = same.parse(same.header("RWT", ["053033"], now))
    assert p["event"] == "RWT" and p["areas"] == ["053033"] and p["station"] == "OASISTST"
    issued, expires, suspect = same.times(p["issued"], p["purge"], now)
    assert issued == now and expires == now + 15 * 60 and not suspect


def test_the_year_is_the_one_nearest_now():
    new_year = calendar.timegm((2027, 1, 1, 0, 10, 0))
    issued, _, suspect = same.times("0010005", "0100", calendar.timegm((2026, 12, 31, 23, 55, 0)))
    assert issued == new_year - 5 * 60 and not suspect         # day 1 heard on 31 December: next year's


def test_a_stale_clock_marks_the_times_suspect():
    _, _, suspect = same.times("2751530", "0045", calendar.timegm((2026, 6, 1, 0, 0, 0)))
    assert suspect


def test_areas_are_named_and_placed_only_when_the_table_can():
    king = same.area("053033", TABLE)
    assert king["name"] == "King County" and king["state"] == "WA" and king["lat"] is not None
    state = same.area("053000", TABLE)
    assert state["lat"] is None and state["name"] == "All of Washington"
    marine = same.area("057130", TABLE)
    assert marine["lat"] is None and marine["name"] != "57130"


def test_names_fall_back_to_the_code():
    assert same.event_name("TOR", TABLE) == "Tornado Warning"
    assert same.event_name("ZZZ", TABLE) == "ZZZ"                   # SAME grows: an unknown code still shows
    assert same.org_name("WXR", TABLE) == "National Weather Service"
    assert same.informational("RWT", TABLE) and not same.informational("TOR", TABLE)


def test_the_watch_list_matches_counties_and_whole_states():
    assert same.matches(["053033"], [])                             # nothing chosen: everything
    assert same.matches(["053033"], ["53033"])
    assert same.matches(["053000"], ["53033"])                      # all of Washington reaches King County
    assert not same.matches(["041051"], ["53033"])


def test_the_county_search_puts_name_prefixes_first():
    rows = same.search("king", TABLE)
    assert rows[0]["name"].startswith("King") and all("code" in r and "state" in r for r in rows)
    assert {r["state"] for r in same.search("king, wa", TABLE)} == {"WA"}
    assert all(r["code"].startswith("53") for r in same.search("530", TABLE))


def test_the_table_comes_from_the_installed_country_pack(monkeypatch):
    same.table.cache_clear()
    monkeypatch.setattr(features, "installed_now", lambda: {"us"})
    assert same.table()["events"]["TOR"] == "Tornado Warning"
    same.table.cache_clear()
    monkeypatch.setattr(features, "installed_now", lambda: set())
    assert same.table() == {}
    same.table.cache_clear()


@pytest.mark.parametrize("code", TABLE["informational"])
def test_every_informational_code_has_a_name(code):
    assert TABLE["events"][code]
