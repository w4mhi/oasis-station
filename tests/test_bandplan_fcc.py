"""common/band_plan_fcc.py -- the 47 CFR 97.301 / 97.305 parser, against the
committed eCFR snapshot.

THE SNAPSHOT IS THE FIXTURE. Every expected number here was read off the rows
of tools/band-plan/sources/ecfr/*.xml as the eCFR served them on 2026-09-15, so
these tests fail the day a refreshed snapshot moves an edge -- which is the
point: a band edge that changes should be noticed, not absorbed.
"""
import hashlib
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools-dev"))   # the builder runs at development time

from oasis.common import band_plan as BP  # noqa: E402
from bandplan_build import fcc as F  # noqa: E402

SNAP = os.path.join(ROOT, "tools-dev", "bandplan_build", "sources", "ecfr")
ALL = ["technician", "general", "advanced", "extra"]


def _read(name):
    with open(os.path.join(SNAP, name), encoding="utf-8") as fh:
        return fh.read()


class SnapshotTests(unittest.TestCase):
    def test_the_snapshot_is_the_one_its_manifest_describes(self):
        # A hand edit to the XML would silently change what every box falls
        # back to. The manifest's hashes are the receipt.
        with open(os.path.join(SNAP, "SNAPSHOT.json"), encoding="utf-8") as fh:
            manifest = json.load(fh)
        for section, meta in manifest["sections"].items():
            with open(os.path.join(SNAP, meta["file"]), "rb") as fh:
                data = fh.read()
            self.assertEqual(hashlib.sha256(data).hexdigest(), meta["sha256"], section)


class Parse301Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ranges, cls.skipped = F.parse_97_301(_read("97.301.xml"))

    def find(self, paragraph, band):
        return sorted((r.lo, r.hi) for r in self.ranges
                      if r.paragraph == paragraph and r.band == band)

    def test_region_2_column_not_region_1(self):
        # Region 1 2 m is 144-146; the United States is Region 2.
        self.assertEqual(self.find("a", "2m"), [(144_000_000, 148_000_000)])

    def test_ditto_rows_continue_the_band_above(self):
        self.assertEqual(self.find("a", "1.25m"),
                         [(219_000_000, 220_000_000), (222_000_000, 225_000_000)])
        self.assertEqual(self.find("a", "13cm"),
                         [(2_300_000_000, 2_310_000_000), (2_390_000_000, 2_450_000_000)])

    def test_units_follow_the_unit_row(self):
        self.assertEqual(self.find("b", "160m"), [(1_800_000, 2_000_000)])
        self.assertEqual(self.find("b", "2200m"), [(135_700, 137_800)])
        self.assertEqual(self.find("a", "5cm"), [(5_650_000_000, 5_925_000_000)])

    def test_decimal_frequencies_are_exact_hz(self):
        # 5.3515 MHz through a float is 5351499.999...; Hz must be exact.
        self.assertEqual(self.find("b", "60m"), [(5_351_500, 5_366_500)])

    def test_75_m_is_the_phone_part_of_80_m(self):
        self.assertEqual(self.find("d", "80m"),
                         [(3_525_000, 3_600_000), (3_800_000, 4_000_000)])

    def test_an_open_ended_row_is_reported_not_dropped(self):
        self.assertTrue(any("Above 275" in s for s in self.skipped), self.skipped)


class PrivilegeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ranges, _ = F.parse_97_301(_read("97.301.xml"))
        cls.priv = F.privileges(ranges)

    def band(self, band):
        return [(p["lo"], p["hi"], p["classes"]) for p in self.priv if p["band"] == band]

    def test_technicians_have_hf_cw_privileges(self):
        """THE BUG THE LEGACY PAGE SHIPPED: 80, 40 and 15 m said General+.
        97.301(e) gives Novice and Technician these segments."""
        self.assertIn((7_025_000, 7_125_000, ALL), self.band("40m"))
        self.assertIn((21_025_000, 21_200_000, ALL), self.band("15m"))
        self.assertIn((3_525_000, 3_600_000, ALL), self.band("80m"))

    def test_40_m_splits_where_the_classes_change(self):
        self.assertEqual(self.band("40m"), [
            (7_000_000, 7_025_000, ["extra"]),
            (7_025_000, 7_125_000, ALL),
            (7_125_000, 7_175_000, ["advanced", "extra"]),
            (7_175_000, 7_300_000, ["general", "advanced", "extra"]),
        ])

    def test_80_and_75_m_are_one_band(self):
        self.assertEqual(self.band("80m"), [
            (3_500_000, 3_525_000, ["extra"]),
            (3_525_000, 3_600_000, ALL),
            (3_600_000, 3_700_000, ["extra"]),
            (3_700_000, 3_800_000, ["advanced", "extra"]),
            (3_800_000, 4_000_000, ["general", "advanced", "extra"]),
        ])

    def test_equal_neighbours_merge_into_one_segment(self):
        self.assertEqual(self.band("2m"), [(144_000_000, 148_000_000, ALL)])

    def test_the_paragraphs_behind_a_segment_are_kept(self):
        seg = next(p for p in self.priv
                   if p["band"] == "40m" and p["lo"] == 7_025_000)
        self.assertEqual(seg["paragraphs"], ["b", "c", "d", "e"])


class Parse305Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ranges, _ = F.parse_97_301(_read("97.301.xml"))
        cls.emissions, cls.skipped = F.parse_97_305(_read("97.305.xml"),
                                                     F.fcc_edges(ranges))

    def find(self, band):
        return [(e.lo, e.hi, e.modes, e.cite) for e in self.emissions if e.band == band]

    def test_an_explicit_range(self):
        self.assertIn((144_100_000, 148_000_000,
                       ["MCW", "phone", "image", "RTTY", "data", "test"],
                       "97.305(c)(4)(iii)"), self.find("2m"))

    def test_entire_band_takes_the_97_301_edges(self):
        self.assertEqual([(lo, hi) for lo, hi, _, _ in self.find("70cm")],
                         [(420_000_000, 450_000_000)])
        # 75 m's "entire band" is the phone band, not the whole of 80 m.
        phone = [(lo, hi) for lo, hi, modes, _ in self.find("80m") if "phone" in modes]
        self.assertEqual(phone, [(3_600_000, 4_000_000)])

    def test_the_missing_comma_in_the_rule_text_still_parses(self):
        # The eCFR cell reads "RTTY, data, test MCW, phone, SS, image".
        modes = next(m for lo, hi, m, _ in self.find("1.25m") if lo == 222_000_000)
        self.assertEqual(sorted(modes), sorted(["RTTY", "data", "test", "MCW",
                                                "phone", "SS", "image"]))

    def test_60_m_channels_outside_the_97_301_edges_are_reported(self):
        # 5.332, 5.348, 5.373 and 5.405 are 97.303(h) channels; 97.301 lists
        # 60 m as 5.3515-5.3665 only. Kept inside, reported outside.
        self.assertIn((5_351_500, 5_366_500), [(lo, hi) for lo, hi, _, _ in self.find("60m")])
        for mhz in ("5.332", "5.348", "5.373", "5.405"):
            self.assertTrue(any(mhz in s for s in self.skipped), mhz)

    def test_an_open_ended_row_is_reported(self):
        self.assertTrue(any("Above 275" in s for s in self.skipped), self.skipped)


class EntriesTests(unittest.TestCase):
    def test_the_parsed_layers_form_a_valid_plan(self):
        """End to end: parse both sections, wrap them in one amateur band per
        FCC band, and the result must pass the same validator a loaded plan
        does."""
        entries, edges, _ = F.to_entries(_read("97.301.xml"), _read("97.305.xml"))
        bands = [{"layer": "band", "kind": "amateur", "id": b, "label": b,
                  "lo": min(lo for lo, _ in spans), "hi": max(hi for _, hi in spans),
                  "source": "cfr-97.301"}
                 for b, spans in sorted(edges.items())]
        plan = {"schema": 1, "id": "test-fcc", "name": "Test",
                "sources": [{"id": "cfr-97.301"}, {"id": "cfr-97.305"}],
                "license_classes": [{"id": c, "label": c} for c in ALL],
                "entries": bands + entries}
        self.assertEqual(BP.validate(plan), [])
        layers = {e["layer"] for e in entries}
        self.assertEqual(layers, {"privilege", "emission"})
        self.assertTrue(all(e["source"] in ("cfr-97.301", "cfr-97.305") for e in entries))
        self.assertTrue(all(e.get("cite") for e in entries))


if __name__ == "__main__":
    unittest.main()
