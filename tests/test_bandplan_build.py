"""common/band_plan_build.py -- assembling us-fcc from the FCC rules and the
curated amateur file.

Built against the committed snapshot and the committed curated file, so these
are the rules the station actually ships with.
"""
import copy
import json
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools-dev"))   # the builder runs at development time

from oasis.common import band_plan as BP  # noqa: E402
from bandplan_build import assemble as B  # noqa: E402
from bandplan_build.fcc import SOURCE_301 as F_SOURCES_301, SOURCE_305 as F_SOURCES_305  # noqa: E402

SOURCES = os.path.join(ROOT, "tools-dev", "bandplan_build", "sources")


def snapshot_rules():
    return B.read_snapshot(os.path.join(SOURCES, "ecfr"))


def curated_text():
    with open(os.path.join(SOURCES, "us-amateur.json"), encoding="utf-8") as fh:
        return fh.read()


def services_text():
    with open(os.path.join(SOURCES, "us-services.json"), encoding="utf-8") as fh:
        return fh.read()


def build(curated=None, services=None):
    doc = curated if curated is not None else B.load_curated(curated_text())
    svc = services if services is not None else B.load_services(services_text())
    return B.build_plan(snapshot_rules(), doc, built_at="2026-09-16T00:00:00Z", services=svc)


def entries(plan, layer, band=None):
    return [e for e in plan["entries"]
            if e["layer"] == layer and (band is None or e.get("band", e.get("id")) == band)]


class BuildTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan, cls.errors, cls.skipped = build()

    def test_the_shipped_sources_build_a_valid_plan(self):
        self.assertEqual(self.errors, [])
        self.assertEqual(BP.validate(self.plan), [])
        self.assertEqual(self.plan["id"], B.PLAN_ID)
        self.assertEqual(self.plan["itu_region"], 2)
        self.assertEqual(len([b for b in entries(self.plan, "band") if b["kind"] == "amateur"]), 27)

    def test_band_edges_come_from_the_fcc_not_the_curated_file(self):
        # The legacy page drew 1.25 m as 222-225; 97.301(a) also gives 219-220.
        band = entries(self.plan, "band", "1.25m")[0]
        self.assertEqual((band["lo"], band["hi"]), (219_000_000, 225_000_000))

    def test_curated_mhz_become_exact_hz(self):
        use = next(e for e in entries(self.plan, "use", "1.25m")
                   if e["label"] == "Links / Control / Local")
        self.assertEqual((use["lo"], use["hi"]), (223_640_000, 223_850_000))

    def test_page_hints_are_hz(self):
        band = entries(self.plan, "band", "70cm")[0]
        self.assertEqual(band["row_breaks"], [440_000_000])
        self.assertEqual(band["extra_ticks"], [426_000_000])

    def test_privileges_and_emissions_only_for_curated_bands(self):
        bands = {e["band"] for e in self.plan["entries"] if e["layer"] in ("privilege", "emission")}
        for band in ("2200m", "630m", "40m", "60m", "13cm", "1mm"):     # every FCC band curated since 2.278.27
            self.assertIn(band, bands)

    def test_no_fcc_band_is_left_out(self):
        lines = [s for s in self.skipped if "not in the curated" in s]
        self.assertEqual(lines, [], self.skipped)          # none left out since 2.278.27

    def test_every_entry_names_its_source(self):
        self.assertTrue(all(e.get("source") for e in self.plan["entries"]))

    def test_the_rules_origin_is_recorded(self):
        src = {s["id"]: s for s in self.plan["sources"]}
        self.assertEqual(src["cfr-97.301"]["as_of"], "2026-09-15")
        self.assertEqual(src["cfr-97.301"]["origin"], "snapshot")
        self.assertTrue(src["cfr-97.301"]["fetched_at"])
        self.assertEqual(src["arrl-plan"]["title"], "ARRL band plan (voluntary)")

    def test_the_legacy_technician_bug_is_gone(self):
        tech = [e for e in entries(self.plan, "privilege", "40m") if "technician" in e["classes"]]
        self.assertEqual([(e["lo"], e["hi"]) for e in tech], [(7_025_000, 7_125_000)])


class ServicesTests(unittest.TestCase):
    """tools/band-plan/sources/us-services.json: what RADIO shows that is not ham radio.

    THE NUMBERS PINNED HERE WERE READ FROM THE RULE TEXT, fetched from the eCFR
    on 2026-09-16, never from memory. Each assertion names the section.
    """

    @classmethod
    def setUpClass(cls):
        cls.plan, cls.errors, cls.skipped = build()
        cls.bands = {e["id"]: e for e in entries(cls.plan, "band")}

    def spots_in(self, band_id):
        return sorted(e["lo"] for e in entries(self.plan, "spot") if e.get("band") == band_id)

    def test_the_shipped_services_build_a_valid_plan(self):
        self.assertEqual(self.errors, [])
        self.assertEqual(BP.validate(self.plan), [])
        kinds = [e["kind"] for e in entries(self.plan, "band")]
        self.assertEqual(kinds.count("amateur"), 27)
        self.assertEqual(len(kinds) - kinds.count("amateur"), 19)

    def span(self, band_id):
        return (self.bands[band_id]["lo"], self.bands[band_id]["hi"])

    def test_values_from_the_rule_text(self):
        self.assertEqual(self.span("cb"), (26_965_000, 27_405_000))            # 95.963
        self.assertEqual(self.span("ism-27"), (26_957_000, 27_283_000))        # 18.301: 27.12 +/- 163 kHz
        self.assertEqual(self.span("fm-broadcast"), (88_000_000, 108_000_000))  # 73.310(a)(11)
        self.assertEqual(self.span("air-voice"), (118_000_000, 136_975_000))   # 87.173(b)
        self.assertEqual(self.span("marine-vhf"), (156_000_000, 162_025_000))  # 80.373(f)
        self.assertEqual(self.span("tv-14-36"), (470_000_000, 608_000_000))    # 73.603: 37 is not TV
        self.assertEqual(self.span("ism-915"), (902_000_000, 928_000_000))     # 18.301: 915 +/- 13 MHz

    def test_ais_is_four_channels(self):
        # 80.393: AIS 3 and 4 at 156.775 and 156.825, AIS 1 and 2 at 161.975 and 162.025.
        ais = sorted(e["lo"] for e in entries(self.plan, "spot") if e["label"].startswith("AIS"))
        self.assertEqual(ais, [156_775_000, 156_825_000, 161_975_000, 162_025_000])

    def test_murs_is_five_channels_and_no_band(self):
        # 95.2763. A band 151.82-154.60 would claim 2.8 MHz that is not MURS.
        murs = sorted(e["lo"] for e in entries(self.plan, "spot") if e["label"] == "MURS")
        self.assertEqual(murs, [151_820_000, 151_880_000, 151_940_000, 154_570_000, 154_600_000])
        self.assertTrue(all(e.get("band") is None for e in entries(self.plan, "spot")
                            if e["label"] == "MURS"))

    def test_noaa_weather_radio_is_its_seven_channels(self):
        # WX1-WX7: 162.400-162.550 MHz in 25 kHz steps, numbered by the NWS out of order.
        self.assertEqual(self.spots_in("noaa-wx"), [162_400_000 + 25_000 * i for i in range(7)])

    def test_every_service_entry_cites_its_rule(self):
        for e in self.plan["entries"]:
            if e["layer"] == "band" and e["kind"] != "amateur":
                self.assertTrue(e.get("source") and e.get("cite"), e["id"])
            if e["layer"] == "spot" and e.get("source") != "arrl-plan":
                self.assertTrue(e.get("source") and e.get("cite"), e["label"])

    def test_services_stay_inside_the_tuner(self):
        for e in self.plan["entries"]:
            if e.get("source") not in ("arrl-plan", F_SOURCES_301, F_SOURCES_305) and e["kind"] != "amateur" \
                    and e["layer"] in ("band", "spot"):
                self.assertGreaterEqual(e["lo"], B.TUNER_LO_HZ)
                self.assertLessEqual(e["hi"], B.TUNER_HI_HZ)

    def test_the_tuner_range_is_the_receivers(self):
        try:
            from oasis.plugins.radio import sources
        except ImportError:
            self.skipTest("numpy not installed (the receiver's DSP runs on the system Python)")
        self.assertEqual((B.TUNER_LO_HZ, B.TUNER_HI_HZ), (sources.RtlSource.min_hz, sources.RtlSource.max_hz))


class ServicesRefusalTests(unittest.TestCase):
    def services(self):
        return B.load_services(services_text())

    def band(self, doc, band_id):
        return next(b for b in doc["bands"] if b["id"] == band_id)

    def test_an_undeclared_overlap_is_refused(self):
        doc = self.services()
        self.band(doc, "ism-915")["overlaps"] = []
        _, errors, _ = build(services=doc)
        self.assertTrue(any("ism-915" in e and "33cm" in e for e in errors), errors)

    def test_one_side_declaring_a_service_overlap_is_enough(self):
        doc = self.services()
        self.band(doc, "cb")["overlaps"] = []
        _, errors, _ = build(services=doc)
        self.assertEqual(errors, [])

    def test_a_stale_overlap_declaration_is_refused(self):
        doc = self.services()
        self.band(doc, "tv-2-4")["overlaps"] = ["fm-broadcast"]
        _, errors, _ = build(services=doc)
        self.assertTrue(any("tv-2-4" in e and "fm-broadcast" in e for e in errors), errors)

    def test_a_service_outside_the_tuner_is_refused(self):
        doc = self.services()
        self.band(doc, "cb")["lo"] = B.mhz("10")
        self.band(doc, "cb")["overlaps"] = []
        self.band(doc, "ism-27")["overlaps"] = []
        _, errors, _ = build(services=doc)
        self.assertTrue(any("cb" in e and "tuner" in e for e in errors), errors)

    def test_a_service_may_not_reuse_an_amateur_band_id(self):
        doc = self.services()
        self.band(doc, "fm-broadcast")["id"] = "2m"
        _, errors, _ = build(services=doc)
        self.assertTrue(any("'2m'" in e for e in errors), errors)

    def test_a_services_file_may_not_declare_amateur_bands(self):
        doc = self.services()
        self.band(doc, "fm-broadcast")["kind"] = "amateur"
        _, errors, _ = build(services=doc)
        self.assertTrue(any("fm-broadcast" in e and "amateur" in e for e in errors), errors)


class CuratedTextTests(unittest.TestCase):
    """Privileges come from 47 CFR 97.301, so no curated text may state them.

    Every one of these sentences is a second source for a fact the generated
    privilege layer already carries -- and ten of the eighteen that shipped in
    segment details were wrong or misleading ("Extra/Advanced only" on stretches
    that are Extra only; "General+" where Technicians hold CW). On the page they
    sat directly above the generated licence line, contradicting it.

    "General" alone is allowed: "General SSB" and "General narrow band" mean
    general-purpose, not a licence class.
    """

    CLASS_WORDS = re.compile(r"\b(Extra|Advanced|Technician|Novice)\b|General\+|General/")

    def test_no_curated_text_restates_a_licence_class(self):
        doc = json.loads(curated_text())
        found = []
        for b in doc["bands"]:
            texts = [b.get("summary", "")] + b.get("notes", [])
            texts += [u.get("detail", "") for u in b["uses"]] + [s.get("detail", "") for s in b["spots"]]
            found += [f"{b['id']}: {t}" for t in texts if self.CLASS_WORDS.search(t)]
        self.assertEqual(found, [])


class RefusalTests(unittest.TestCase):
    def curated(self):
        return B.load_curated(curated_text())

    def test_a_use_in_a_gap_between_fcc_ranges_is_refused(self):
        """220-222 MHz is inside 1.25 m's min..max but in NO 97.301 range. A
        check against min/max alone would draw a sub-band where no amateur may
        transmit."""
        doc = self.curated()
        band = next(b for b in doc["bands"] if b["id"] == "1.25m")
        band["uses"].append({"lo": B.mhz("220.5"), "hi": B.mhz("221"), "kind": "digital",
                             "label": "Nowhere", "detail": ""})
        _, errors, _ = build(doc)
        self.assertTrue(any("1.25m" in e and "97.301" in e for e in errors), errors)

    def test_a_spot_outside_the_fcc_edges_is_refused(self):
        doc = self.curated()
        band = next(b for b in doc["bands"] if b["id"] == "2m")
        band["spots"].append({"freq": B.mhz("148.5"), "kind": "calling",
                              "label": "148.500", "detail": ""})
        _, errors, _ = build(doc)
        self.assertTrue(any("148500000" in e or "148.5" in e for e in errors), errors)

    def test_a_curated_band_the_fcc_does_not_have_is_refused(self):
        doc = self.curated()
        extra = copy.deepcopy(doc["bands"][0])
        extra["id"] = "4m"
        doc["bands"].append(extra)
        _, errors, _ = build(doc)
        self.assertTrue(any("4m" in e for e in errors), errors)

    def test_load_curated_insists_on_mhz(self):
        doc = json.loads(curated_text())
        doc["unit"] = "kHz"
        with self.assertRaises(ValueError):
            B.load_curated(json.dumps(doc))

    def test_load_curated_reads_decimals_exactly(self):
        doc = B.load_curated('{"unit": "MHz", "source": {"id": "x"}, "bands": '
                             '[{"id": "60m", "uses": [{"lo": 5.3515, "hi": 5.3665}]}]}')
        self.assertEqual(doc["bands"][0]["uses"][0]["lo"], 5_351_500)


if __name__ == "__main__":
    unittest.main()
