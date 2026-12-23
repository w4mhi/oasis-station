"""Band plans (common/band_plan.py): the validator, ported from old oasis's
tests/test_band_plan.py, and the station's plan, which only its country pack
ships (decided 2026-10-02: nothing loads a plan on the station)."""
import json
import unittest
from pathlib import Path

import pytest

from oasis.common import band_plan as BP
from oasis.common import features

US = Path(__file__).resolve().parent.parent / "src" / "oasis" / "configuration" / "us" / "band-plans" / "us-fcc.json"


def plan(**over):
    p = {
        "schema": 1, "id": "de-darc", "name": "Germany (DARC)",
        "sources": [{"id": "darc"}],
        "license_classes": [{"id": "a", "label": "Class A"}],
        "entries": [
            {"layer": "band", "kind": "amateur", "id": "2m", "label": "2 m",
             "lo": 144_000_000, "hi": 146_000_000, "row_breaks": [145_000_000],
             "source": "darc"},
            {"layer": "use", "band": "2m", "kind": "fm-repeater", "label": "FM Repeater",
             "lo": 145_600_000, "hi": 145_800_000},
            {"layer": "spot", "band": "2m", "kind": "calling", "label": "145.500",
             "lo": 145_500_000, "hi": 145_500_000},
            {"layer": "privilege", "band": "2m", "lo": 144_000_000, "hi": 146_000_000,
             "classes": ["a"]},
            {"layer": "emission", "band": "2m", "lo": 144_000_000, "hi": 146_000_000,
             "modes": ["phone"]},
            {"layer": "band", "kind": "weather", "id": "wx", "label": "Weather",
             "lo": 162_400_000, "hi": 162_550_000},
        ],
    }
    p.update(over)
    return p


def with_entry(i, **over):
    p = plan()
    p["entries"][i] = dict(p["entries"][i], **over)
    return p


class ValidateTests(unittest.TestCase):
    def assertError(self, p, *fragments):
        errors = BP.validate(p)
        self.assertTrue(errors, "expected an error")
        joined = " | ".join(errors)
        for f in fragments:
            self.assertIn(f, joined)

    def test_a_good_plan_has_no_errors(self):
        self.assertEqual(BP.validate(plan()), [])

    def test_optional_layers_are_optional(self):
        p = plan(license_classes=None)
        p["entries"] = [e for e in p["entries"] if e["layer"] not in ("privilege", "emission")]
        del p["license_classes"]
        self.assertEqual(BP.validate(p), [])

    def test_not_an_object(self):
        self.assertError([], "object")

    def test_schema(self):
        self.assertError(plan(schema=2), "schema")

    def test_id_shape(self):
        self.assertError(plan(id="DE DARC"), "id")
        self.assertError(plan(id="../x"), "id")

    def test_name_required(self):
        self.assertError(plan(name=""), "name")

    def test_unknown_kind_names_the_entry_and_the_kind(self):
        # The fm-rpt / fm-simp / dig drift in the legacy 1.25 m file.
        self.assertError(with_entry(1, kind="fm-rpt"), "entry 1", "fm-rpt")

    def test_unknown_layer(self):
        self.assertError(with_entry(1, layer="segment"), "entry 1", "segment")

    def test_frequencies_are_integer_hz(self):
        self.assertError(with_entry(1, lo=145.6), "entry 1", "lo")
        self.assertError(with_entry(1, lo=True), "entry 1", "lo")
        self.assertError(with_entry(1, lo=-1), "entry 1", "lo")

    def test_lo_not_above_hi(self):
        self.assertError(with_entry(1, lo=145_900_000), "entry 1")

    def test_a_spot_is_one_frequency(self):
        self.assertError(with_entry(2, hi=145_600_000), "entry 2", "spot")

    def test_a_use_must_sit_inside_its_band(self):
        self.assertError(with_entry(1, hi=146_100_000), "entry 1", "2m")

    def test_a_use_must_name_a_band_that_exists(self):
        self.assertError(with_entry(1, band="70cm"), "entry 1", "70cm")

    def test_band_ids_are_unique(self):
        self.assertError(with_entry(5, id="2m", kind="amateur",
                                    lo=144_000_000, hi=146_000_000), "2m")

    def test_privilege_classes_must_be_declared(self):
        self.assertError(with_entry(3, classes=["extra"]), "entry 3", "extra")

    def test_emission_needs_modes(self):
        self.assertError(with_entry(4, modes=[]), "entry 4", "modes")

    def test_row_breaks_inside_the_band(self):
        self.assertError(with_entry(0, row_breaks=[150_000_000]), "entry 0", "row_breaks")

    def test_band_text_hints(self):
        self.assertEqual(BP.validate(with_entry(0, title="2 Meters", notes=["146.52 calling"],
                                                extra_ticks=[145_500_000])), [])
        self.assertError(with_entry(0, notes="146.52 calling"), "entry 0", "notes")
        self.assertError(with_entry(0, notes=[146.52]), "entry 0", "notes")
        self.assertError(with_entry(0, title=2), "entry 0", "title")

    def test_extra_ticks_inside_the_band(self):
        self.assertError(with_entry(0, extra_ticks=[143_000_000]), "entry 0", "extra_ticks")

    def test_a_source_must_be_declared(self):
        self.assertError(with_entry(0, source="arrl"), "entry 0", "arrl")

    def test_too_many_entries(self):
        p = plan()
        p["entries"] = p["entries"] * (BP.MAX_ENTRIES // len(p["entries"]) + 1)
        self.assertError(p, str(BP.MAX_ENTRIES))


class ParseTests(unittest.TestCase):
    def test_parse_good_text(self):
        p, errors = BP.parse_plan(json.dumps(plan()))
        self.assertEqual(errors, [])
        self.assertEqual(p["id"], "de-darc")

    def test_parse_bad_json_is_a_sentence(self):
        p, errors = BP.parse_plan("{not json")
        self.assertIsNone(p)
        self.assertIn("JSON", errors[0])

    def test_parse_refuses_oversize_before_parsing(self):
        p, errors = BP.parse_plan(" " * (BP.MAX_BYTES + 1))
        self.assertIsNone(p)
        self.assertIn("large", errors[0])




@pytest.fixture
def station(tmp_path, monkeypatch):
    """A station with the US pack installed."""
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(features, "installed_now", lambda: {"us"})
    return tmp_path


def test_the_station_shows_its_country_packs_plan(station):
    assert BP.station_plan_id() == "us-fcc" and BP.load_plan("us-fcc")["name"] == "United States (FCC)"


def test_the_romanian_pack_shows_ancoms_plan(station, monkeypatch):
    monkeypatch.setattr(features, "installed_now", lambda: {"ro"})
    assert BP.station_plan_id() == "ro-ancom" and BP.load_plan("ro-ancom")["name"] == "România (ANCOM)"


def test_no_country_pack_no_plan(station, monkeypatch):
    monkeypatch.setattr(features, "installed_now", lambda: set())
    assert BP.station_plan_id() is None and BP.load_plan("us-fcc") is None


def test_only_a_shipped_plan_is_ever_read(station):
    (station / "band-plans").mkdir()
    (station / "band-plans" / "de-darc.json").write_text(json.dumps(plan()))
    assert BP.load_plan("de-darc") is None and BP.load_plan("../station") is None and BP.load_plan(None) is None


@pytest.mark.parametrize("pack", sorted(p for p, m in features.manifests().items() if m.get("band_plans")))
def test_every_country_packs_plan_is_valid_and_named_as_shipped(pack):
    # A pack's band plan (manifest "band_plans", its band-plans/<id>.json) must
    # pass the validator: the US one is built by tools-dev, others are written.
    for plan_id in features.manifest(pack)["band_plans"]:
        doc = json.loads((features.paths.config(pack, "band-plans", f"{plan_id}.json")).read_text())
        assert BP.validate(doc) == [] and doc["id"] == plan_id, (pack, plan_id)
