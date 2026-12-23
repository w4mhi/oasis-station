"""KEPS from a Winlink reply into the roster (plugins/satellites/keps.py): newer
elements replace older, nothing is added, and the DATA card dates the roster
by its elements once they come this way."""
import calendar

import pytest

from oasis.plugins.satellites import data, keps, roster

OLD = ("1 07530U 74089B   26278.26412103 -.00000040  00000+0  37435-4 0  9997",
       "2 07530 101.9911 292.6591 0011944 281.6714 141.1733 12.53699853374310")
# AO-7 as the .46 reply carried it, 2026-10-21 (epoch 26293).
NEW = ("1 07530U 74089B   26293.01895584 -.00000037  00000+0  62063-4 0  9996",
       "2 07530 101.9900 307.5639 0011965 252.8207 135.1561 12.53700116376169")
OTHER = ("1 99998U 00000A   26293.00000000  .00000000  00000+0  00000+0 0  9990",
         "2 99998  98.0000   0.0000 0010000   0.0000   0.0000 14.50000000 10000")


@pytest.fixture
def kept(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    doc = {"built_at": "2026-10-05T00:00:00Z", "satellites": [
        {"norad": 7530, "name": "OSCAR 7", "l1": OLD[0], "l2": OLD[1]},
        {"norad": 25544, "name": "ISS", "l1": OLD[0].replace("07530", "25544"), "l2": OLD[1]}]}
    roster.save(doc, keps.path())
    return doc


def reply(*sats):
    return "\r\n".join(line for name, (l1, l2) in sats for line in (name, l1, l2)) + "\r\n"


def test_newer_elements_replace_older_and_nothing_is_added(kept):
    r = keps.apply(reply(("OSCAR 7 (AO-7)", NEW), ("NOT KEPT", OTHER)), now=calendar.timegm((2026, 10, 21, 1, 0, 0)))
    assert r == {"updated": 1, "missing": 1, "offered": 2}
    doc = roster.load(keps.path())
    assert [s["norad"] for s in doc["satellites"]] == [7530, 25544]
    assert doc["satellites"][0]["l1"] == NEW[0]
    assert (doc["tles_from"], doc["tles_at"]) == ("winlink", "2026-10-21T01:00:00Z")


def test_older_elements_are_never_taken(kept):
    keps.apply(reply(("OSCAR 7", NEW)))
    assert keps.apply(reply(("OSCAR 7", OLD)))["updated"] == 0
    assert roster.load(keps.path())["satellites"][0]["l1"] == NEW[0]


def test_a_reply_with_no_elements_is_refused(kept):
    with pytest.raises(ValueError):
        keps.apply("Unable to complete Inquiry")


def test_the_data_card_dates_the_roster_by_its_newest_elements(kept):
    built = data.roster()["updated_at"]
    keps.apply(reply(("OSCAR 7", NEW)), now=calendar.timegm((2026, 10, 21, 1, 0, 0)))
    assert data.roster()["updated_at"] > built
