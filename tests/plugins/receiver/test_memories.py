"""services/receiver/common/memories.py — the station's memory list.

Server-side because it is station data: it must survive a kiosk reflash and read
the same on the phone and the touchscreen. The spectrum style and the volume are
the opposite, and stay in the browser.
"""
import json
import os
import sys
import tempfile
import unittest


from oasis.plugins.receiver import memories as M  # noqa: E402


class CleanTests(unittest.TestCase):
    def test_it_keeps_what_the_radio_can_reach(self):
        kept, dropped = M.clean([{"label": "2m call", "f": 146_520_000, "mode": "NFM"}])
        self.assertEqual(kept, [{"label": "2m call", "f": 146_520_000, "mode": "NFM"}])
        self.assertEqual(dropped, 0)

    def test_out_of_range_is_dropped_and_counted(self):
        # A CHIRP plan legitimately holds HF and 23 cm channels this tuner cannot
        # reach. Importing them would fill the list with rows that refuse to tune.
        # 2.x: 2.4 GHz is kept (the Pluto reaches 6 GHz); HF and beyond 6 GHz are not.
        kept, dropped = M.clean([
            {"label": "HF net", "f": 7_200_000, "mode": "LSB"},
            {"label": "way up", "f": 7_000_000_000, "mode": "NFM"},
            {"label": "2.4 GHz", "f": 2_400_000_000, "mode": "NFM"},
        ])
        self.assertEqual([m["label"] for m in kept], ["2.4 GHz"])
        self.assertEqual(dropped, 2)

    def test_an_unknown_mode_is_dropped(self):
        _, dropped = M.clean([{"label": "dstar", "f": 145_000_000, "mode": "DV"}])
        self.assertEqual(dropped, 1)

    def test_mode_case_does_not_matter(self):
        kept, _ = M.clean([{"label": "x", "f": 145_000_000, "mode": "nfm"}])
        self.assertEqual(kept[0]["mode"], "NFM")

    def test_an_unnamed_memory_is_named_by_its_dial(self):
        # Losing the channel over a blank name would be punishing the wrong thing.
        kept, _ = M.clean([{"label": "  ", "f": 145_800_000, "mode": "NFM"}])
        self.assertEqual(kept[0]["label"], "145.800")

    def test_junk_cannot_get_in(self):
        kept, dropped = M.clean(["nope", None, {"f": "abc"}, {}, 42])
        self.assertEqual(kept, [])
        self.assertEqual(dropped, 5)

    def test_none_and_empty_are_not_errors(self):
        self.assertEqual(M.clean(None), ([], 0))
        self.assertEqual(M.clean([]), ([], 0))

    def test_the_list_is_capped(self):
        kept, dropped = M.clean([{"label": str(i), "f": 145_000_000, "mode": "NFM"}
                                 for i in range(M.MAX_ENTRIES + 20)])
        self.assertEqual(len(kept), M.MAX_ENTRIES)
        self.assertGreater(dropped, 0)


def _fresh(tmp):
    os.makedirs(os.path.join(tmp, "receiver"), exist_ok=True)


class RoundTripTests(unittest.TestCase):
    def test_save_then_load(self):
        with tempfile.TemporaryDirectory() as tmp:
            _fresh(tmp)
            kept, dropped = M.save_bank(tmp, "presets", [
                {"label": "2m call", "f": 146_520_000, "mode": "NFM"},
                {"label": "HF", "f": 7_200_000, "mode": "LSB"},
            ])
            self.assertEqual(len(kept), 1)
            self.assertEqual(dropped, 1)
            self.assertEqual(M.load_banks(tmp)["presets"], kept)

    def test_a_station_that_never_saved_has_two_empty_banks(self):
        # A fresh install is not a fault, and a MISSING bank must come back
        # empty rather than absent -- the card indexes both without checking.
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(M.load_banks(tmp), {"presets": [], "stored": []})

    def test_a_save_replaces_rather_than_appends(self):
        # The API takes the WHOLE list precisely so the merge happens in one
        # place; an appending store would grow forever on every tab that saved.
        with tempfile.TemporaryDirectory() as tmp:
            _fresh(tmp)
            M.save_bank(tmp, "presets", [{"label": "a", "f": 145_000_000, "mode": "NFM"}])
            M.save_bank(tmp, "presets", [{"label": "b", "f": 146_000_000, "mode": "NFM"}])
            self.assertEqual([m["label"] for m in M.load_banks(tmp)["presets"]], ["b"])


class TwoBanksTests(unittest.TestCase):
    """THE WHOLE POINT: storing a station must not touch the repeater plan."""

    def test_saving_one_bank_leaves_the_other_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            _fresh(tmp)
            M.save_bank(tmp, "presets", [
                {"label": "ARESR1", "f": 147_080_000, "mode": "NFM", "ch": 1,
                 "tone": {"kind": "TSQL", "hz": 103.5}}])
            M.save_bank(tmp, "stored", [
                {"label": "KQED", "f": 100_700_000, "mode": "WFM"}])
            banks = M.load_banks(tmp)
            self.assertEqual([m["label"] for m in banks["presets"]], ["ARESR1"])
            self.assertEqual([m["label"] for m in banks["stored"]], ["KQED"])
            # and the plan kept everything that makes it a plan
            self.assertEqual(banks["presets"][0]["ch"], 1)
            self.assertEqual(banks["presets"][0]["tone"]["hz"], 103.5)

    def test_reloading_a_plan_does_not_wipe_what_was_stored(self):
        # LOAD replaces the presets wholesale. That is what it is for, and it
        # must not reach the operator's own list.
        with tempfile.TemporaryDirectory() as tmp:
            _fresh(tmp)
            M.save_bank(tmp, "stored", [{"label": "KQED", "f": 100_700_000, "mode": "WFM"}])
            for _ in range(3):
                M.save_bank(tmp, "presets", [
                    {"label": "NEW", "f": 146_520_000, "mode": "NFM"}])
            self.assertEqual([m["label"] for m in M.load_banks(tmp)["stored"]], ["KQED"])

    def test_an_unknown_bank_is_refused_by_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            _fresh(tmp)
            with self.assertRaises(ValueError) as cm:
                M.save_bank(tmp, "favourites", [])
            self.assertIn("favourites", str(cm.exception))
            for b in M.BANKS:
                self.assertIn(b, str(cm.exception))


class MigrationTests(unittest.TestCase):
    """A station that ran before the split keeps its repeater list."""

    def test_a_flat_list_becomes_the_presets(self):
        # 172 CHIRP entries on .46 when this shipped. They are a PLAN, so
        # presets is not a guess about where they belong.
        with tempfile.TemporaryDirectory() as tmp:
            _fresh(tmp)
            with open(M.path(tmp), "w", encoding="utf-8") as fh:
                json.dump({"memories": [
                    {"label": "ARESR1", "f": 147_080_000, "mode": "NFM", "ch": 1},
                    {"label": "ARESR2", "f": 147_160_000, "mode": "NFM", "ch": 2}]}, fh)
            banks = M.load_banks(tmp)
            self.assertEqual([m["label"] for m in banks["presets"]], ["ARESR1", "ARESR2"])
            self.assertEqual(banks["stored"], [])

    def test_the_legacy_key_loses_to_a_real_presets_bank(self):
        # Once migrated, a leftover `memories` key must not come back and
        # overwrite what the operator has since loaded.
        with tempfile.TemporaryDirectory() as tmp:
            _fresh(tmp)
            with open(M.path(tmp), "w", encoding="utf-8") as fh:
                json.dump({"memories": [{"label": "OLD", "f": 147_000_000, "mode": "NFM"}],
                           "presets": [{"label": "NEW", "f": 146_520_000, "mode": "NFM"}]}, fh)
            self.assertEqual([m["label"] for m in M.load_banks(tmp)["presets"]], ["NEW"])

    def test_the_first_save_drops_the_legacy_key_for_good(self):
        with tempfile.TemporaryDirectory() as tmp:
            _fresh(tmp)
            with open(M.path(tmp), "w", encoding="utf-8") as fh:
                json.dump({"memories": [
                    {"label": "ARESR1", "f": 147_080_000, "mode": "NFM"}]}, fh)
            M.save_bank(tmp, "stored", [{"label": "KQED", "f": 100_700_000, "mode": "WFM"}])
            with open(M.path(tmp), encoding="utf-8") as fh:
                raw = json.load(fh)
            self.assertNotIn("memories", raw)
            self.assertEqual(sorted(raw), ["presets", "stored"])
            # and the migration carried the plan across on the way
            self.assertEqual([m["label"] for m in raw["presets"]], ["ARESR1"])

    def test_a_file_that_is_not_a_dict_is_not_a_crash(self):
        with tempfile.TemporaryDirectory() as tmp:
            _fresh(tmp)
            with open(M.path(tmp), "w", encoding="utf-8") as fh:
                json.dump(["nonsense"], fh)
            self.assertEqual(M.load_banks(tmp), {"presets": [], "stored": []})


class ChannelAndToneTests(unittest.TestCase):
    """The two reference fields, carried for the radio that TRANSMITS.

    Neither does anything here: there is no CTCSS decoder in this receiver and
    the squelch is a channel-power threshold. They are stored so the operator can
    set the tone, and find the channel, on the radio that keys up.
    """

    def test_a_channel_number_and_a_tone_survive(self):
        kept, _ = M.clean([{"label": "rptr", "f": 147_100_000, "mode": "NFM",
                            "ch": 2, "tone": {"kind": "TONE", "hz": 123}}])
        self.assertEqual(kept[0]["ch"], 2)
        self.assertEqual(kept[0]["tone"], {"kind": "TONE", "hz": 123.0})

    def test_a_dtcs_code_is_padded(self):
        kept, _ = M.clean([{"label": "d", "f": 146_000_000, "mode": "NFM",
                            "tone": {"kind": "DTCS", "code": "65"}}])
        self.assertEqual(kept[0]["tone"], {"kind": "DTCS", "code": "065"})

    def test_a_bad_tone_drops_the_tone_not_the_row(self):
        # The frequency is what the memory is FOR. Losing the channel because
        # its tone was malformed would be a poor trade.
        kept, dropped = M.clean([
            {"label": "a", "f": 146_000_000, "mode": "NFM",
             "tone": {"kind": "TONE", "hz": 9999}},
            {"label": "b", "f": 146_000_000, "mode": "NFM", "tone": "103.5"},
            {"label": "c", "f": 146_000_000, "mode": "NFM", "ch": -4},
        ])
        self.assertEqual(len(kept), 3)
        self.assertEqual(dropped, 0)
        for entry in kept:
            self.assertNotIn("tone", entry)
        self.assertNotIn("ch", kept[2])

    def test_markup_cannot_ride_in_on_a_tone_kind(self):
        # The kind is printed straight into the row, so it may only ever be a
        # short alphanumeric token.
        kept, _ = M.clean([{"label": "x", "f": 146_000_000, "mode": "NFM",
                            "tone": {"kind": "<b>x", "hz": 100}}])
        self.assertNotIn("tone", kept[0])

    def test_an_unknown_kind_keeps_its_own_name(self):
        # Flattening it to TONE would be a guess, and guessing which kind a
        # channel uses is how a repeater silently fails to open.
        kept, _ = M.clean([{"label": "x", "f": 146_000_000, "mode": "NFM",
                            "tone": {"kind": "Cross", "hz": 100}}])
        self.assertEqual(kept[0]["tone"], {"kind": "CROSS", "hz": 100.0})

    def test_a_memory_without_either_is_normal(self):
        # A Memory station has no plan behind it.
        kept, dropped = M.clean([{"label": "x", "f": 146_000_000, "mode": "NFM"}])
        self.assertEqual(kept, [{"label": "x", "f": 146_000_000, "mode": "NFM"}])
        self.assertEqual(dropped, 0)

    def test_an_older_stored_list_still_loads(self):
        # Entries written before these fields existed have neither, and must not
        # be dropped by the validator that now knows about them.
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "receiver"), exist_ok=True)
            with open(M.path(tmp), "w", encoding="utf-8") as fh:
                json.dump({"memories": [
                    {"label": "old", "f": 146_520_000, "mode": "NFM"}]}, fh)
            self.assertEqual(len(M.load_banks(tmp)["presets"]), 1)


class ShiftDirection(unittest.TestCase):
    """The +/- a repeater is announced with.

    Kept for the same reason the tone is: the receiver cannot act on either,
    but a memory list is where a repeater is written down and the operator
    reads it aloud. "ARESR1, 147.080, plus, tone 103.5."
    """

    def test_a_direction_is_kept(self):
        out, dropped = M.clean([{"label": "ARESR1", "f": 147080000,
                                 "mode": "NFM", "shift": "+"}])
        self.assertEqual(out[0]["shift"], "+")
        self.assertEqual(dropped, 0)

    def test_minus_too(self):
        out, _ = M.clean([{"label": "R", "f": 443000000, "mode": "NFM",
                           "shift": "-"}])
        self.assertEqual(out[0]["shift"], "-")

    def test_simplex_carries_no_shift_key_at_all(self):
        # Absent, not empty-string: the card tests truthiness, and a key that is
        # always present invites a row that prints a bare space after the
        # frequency on every simplex channel.
        out, _ = M.clean([{"label": "CALLING", "f": 146520000, "mode": "NFM"}])
        self.assertNotIn("shift", out[0])

    def test_anything_that_is_not_a_direction_is_refused(self):
        # CHIRP writes "split" and "off" on some versions, and a hand-edited
        # file can hold anything. None of it may be printed as a shift.
        for bad in ("split", "off", "±", "+-", "up", "0.6", "  ", 1, None, ["+"]):
            with self.subTest(bad=bad):
                out, _ = M.clean([{"label": "X", "f": 147080000,
                                   "mode": "NFM", "shift": bad}])
                self.assertNotIn("shift", out[0])

    def test_the_offset_magnitude_is_not_stored(self):
        out, _ = M.clean([{"label": "X", "f": 147080000, "mode": "NFM",
                           "shift": "+", "offset": 600000}])
        self.assertNotIn("offset", out[0])


# AT THE END, AND IT WAS NOT. This block sat above ChannelAndToneTests with 12
# more tests defined below it, so `python3 tests/test_receiver_memories.py` ran
# 11 while `unittest discover` ran 23 -- unittest.main() fires before the later
# classes exist. CI discovers, so the file always looked complete; anyone
# running it on its own got a green result for half of it.
if __name__ == "__main__":
    unittest.main()


def test_a_memory_takes_every_mode_the_receiver_remembers():
    """DMR could not be stored (2026-10-22): the banks kept their own mode list. Held equal now."""
    from oasis.plugins.receiver import last_station
    assert sorted(M.MODES) == sorted(last_station.MODES)
    kept, dropped = M.clean([{"label": "dmr", "f": 433_325_000, "mode": "DMR"}])
    assert dropped == 0 and kept[0]["mode"] == "DMR"
