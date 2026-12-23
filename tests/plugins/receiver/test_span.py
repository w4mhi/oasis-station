"""The receiver's selectable spectrum window.

The front-end rate used to be a constant nothing could reach. It is selectable
now, and the interesting part is not the plumbing -- it is that NARROWING the
window can strand the frequency the operator is listening to outside it.
"""
import pytest  # noqa: E402

# The DSP runs on the system Python with Debian's python3-numpy; the project
# venv has none, so these run where numpy is (the Pi, a numpy venv) and skip here.
pytest.importorskip("numpy")

import unittest

from oasis.plugins.radio import chain as chain_mod
from oasis.plugins.radio import engine as rxe


class LegalRatesTest(unittest.TestCase):
    def test_every_offered_rate_divides_both_ways(self):
        """A rate must reach the 240 kHz IF exactly AND divide the RTL's 28.8 MHz
        reference exactly, or the tuner lands on fractional-N artifacts."""
        for hz in chain_mod.FRONT_END_RATES:
            self.assertEqual(hz % chain_mod.IF_RATE, 0,
                             f"{hz} does not divide to the IF")
            self.assertEqual(28_800_000 % hz, 0,
                             f"28.8 MHz / {hz} is not an integer")

    def test_widest_first(self):
        rates = list(chain_mod.FRONT_END_RATES)
        self.assertEqual(rates, sorted(rates, reverse=True))
        self.assertEqual(rates[0], chain_mod.FRONT_END_RATE,
                         "the default is not the first entry")

    def test_the_guard_rejects_everything_else(self):
        # 2.4 Msps satisfies BOTH divisions and is still refused: it is wider,
        # and widening needs STAGE1_TAPS to grow with the decimation factor or
        # the discarded band aliases into the IF.
        for bad in (2_400_000, 1_024_000, 240_001, 0, -1, None, "1.2M"):
            self.assertFalse(chain_mod.is_front_end_rate(bad), f"{bad!r} accepted")


class SetSampleRateTest(unittest.TestCase):
    def _engine(self, **kw):
        kw.setdefault("serial", "TEST")
        kw.setdefault("center_hz", 146_520_000)
        return rxe.Engine(**kw)

    def test_narrowing_recentres_a_stranded_station(self):
        """THE ONE THAT MATTERS. 147.1 MHz is 580 kHz above centre: inside a
        1.2 MHz window and outside a 960 kHz one. Carrying the shift across
        would point the rotator past the edge of the band the dongle now
        delivers -- the operator keeps their frequency on the display and hears
        noise."""
        eng = self._engine()
        eng.tune(147_100_000)
        self.assertTrue(eng.in_window(147_100_000))
        self.assertEqual(eng.chain.shift_hz, 580_000)

        eng.set_sample_rate(960_000)

        self.assertEqual(eng.tuned_hz, 147_100_000, "the operator's frequency moved")
        self.assertTrue(eng.in_window(147_100_000), "tuned frequency left the window")
        self.assertEqual(eng.center_hz, 147_100_000, "the front end was not recentred")
        self.assertEqual(eng.chain.shift_hz, 0.0)

    def test_narrowing_keeps_a_station_that_still_fits(self):
        eng = self._engine()
        eng.tune(146_700_000)                      # 180 kHz up: fits both windows
        eng.set_sample_rate(960_000)
        self.assertEqual(eng.center_hz, 146_520_000, "recentred when it did not need to")
        self.assertEqual(eng.chain.shift_hz, 180_000)

    def test_the_mode_survives(self):
        """Rebuilding at the default would drop the operator back to NFM mid-net."""
        eng = self._engine(mode="USB")
        eng.set_sample_rate(960_000)
        self.assertEqual(eng.chain.mode, "USB")
        self.assertEqual(eng.chain.audio_rate, 12_000)

    def test_the_chain_is_rebuilt_for_the_new_rate(self):
        """d1 changes with the rate, so every filter below it is wrong for the
        new one. The old chain object must not survive."""
        eng = self._engine()
        before = eng.chain
        eng.set_sample_rate(960_000)
        self.assertIsNot(eng.chain, before)
        self.assertEqual(eng.chain.sample_rate, 960_000)
        self.assertEqual(eng.sample_rate, 960_000)

    def test_the_window_follows(self):
        eng = self._engine()
        self.assertEqual(eng.window, (145_920_000, 147_120_000))
        eng.set_sample_rate(960_000)
        self.assertEqual(eng.window, (146_040_000, 147_000_000))

    def test_setting_the_same_rate_changes_nothing(self):
        """Each change costs a source restart and about half a second of
        silence. Returning False is what lets the caller not pay it."""
        eng = self._engine()
        before = eng.chain
        self.assertFalse(eng.set_sample_rate(chain_mod.FRONT_END_RATE))
        self.assertIs(eng.chain, before, "the chain was rebuilt for no change")

    def test_an_illegal_rate_raises_and_changes_nothing(self):
        eng = self._engine()
        before, chain_before = eng.sample_rate, eng.chain
        with self.assertRaises(ValueError):
            eng.set_sample_rate(2_400_000)
        self.assertEqual(eng.sample_rate, before, "the engine was left half-changed")
        self.assertIs(eng.chain, chain_before)

    def test_the_status_reports_the_new_rate(self):
        """The card reads the window off status; a rate the daemon changed and
        did not report would leave the scope drawing the wrong axis."""
        eng = self._engine()
        eng.set_sample_rate(960_000)
        self.assertEqual(eng.status()["sample_rate"], 960_000)


if __name__ == "__main__":
    unittest.main()
