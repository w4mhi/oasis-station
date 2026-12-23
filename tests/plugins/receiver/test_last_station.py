"""services/receiver/common/last_station.py — the radio comes back where it was.

WHY THIS IS SERVER STATE AND NOT localStorage. The request arrived as "keep the
last station in localStorage", and the mechanism changed on the maintainer's
ruling once the failure it was really about came into view: on 2026-09-19 the
receiver on .46 was stopped and restarted repeatedly under him while he was
listening, and every restart came back on the daemon's cold-start default. A
browser key cannot fix that -- the daemon is what restarts, the daemon is what
chooses the frequency, and it may well restart with no browser open at all.

So the receiver remembers its own dial, the same way memories.py holds the bank:
one JSON file under configuration/, written whole. The rule memories.py states
applies here too -- station data reads the same on the phone, the touchscreen
and the kiosk, and the spectrum style stays per-browser because it genuinely is.

NEVER RAISES, on purpose. This file is read on the startup path of a radio. A
corrupt or half-written one must cost the operator the memory of where they
were, which is a small thing, and never the receiver itself.
"""
import json
import os
import tempfile
import unittest

from oasis.plugins.receiver import last_station as LS



try:
    import numpy  # noqa: F401
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

class ABoxWithNoMemoryYet(unittest.TestCase):

    def setUp(self):
        self.root = tempfile.mkdtemp()

    def test_nothing_stored_is_no_answer_not_a_wrong_one(self):
        self.assertEqual(LS.load(self.root), (None, None))

    def test_the_caller_supplies_the_default_not_this_module(self):
        # DELIBERATE. 146.520M lives on receiver-daemon.py's --freq, where the
        # comment explaining why it is the 2m calling channel already lives.
        # A second copy here is a second place to change it and a second place
        # to forget. See the tripwire below.
        self.assertFalse(hasattr(LS, "DEFAULT_HZ"))

    def test_a_missing_directory_is_not_an_error(self):
        self.assertEqual(LS.load(os.path.join(self.root, "nope")), (None, None))


class WhatItRemembers(unittest.TestCase):

    def setUp(self):
        self.root = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.root, "receiver"), exist_ok=True)

    def test_a_station_survives_the_round_trip(self):
        LS.remember(162_550_000, "NFM", self.root)
        self.assertEqual(LS.load(self.root), (162_550_000, "NFM"))

    def test_the_mode_travels_with_the_frequency(self):
        # THE WHOLE REASON MODE IS STORED. 144.200 is the 2 m SSB calling
        # frequency: restored in NFM it is an unreadable hiss, with the dial
        # reading exactly right. Both tuners reach it, which 40 m is not -- the
        # dongle starts at 24 MHz and the Pluto at 70, so an HF example here
        # would be testing a station neither radio can tune.
        LS.remember(144_200_000, "USB", self.root)
        self.assertEqual(LS.load(self.root), (144_200_000, "USB"))

    def test_remembering_again_replaces_rather_than_appends(self):
        LS.remember(146_520_000, "NFM", self.root)
        LS.remember(145_500_000, "NFM", self.root)
        self.assertEqual(LS.load(self.root), (145_500_000, "NFM"))

    def test_it_writes_where_memories_writes(self):
        LS.remember(146_520_000, "NFM", self.root)
        self.assertTrue(os.path.isfile(
            os.path.join(self.root, "receiver", LS.FILENAME)))

    def test_the_file_is_readable_json_a_human_can_fix(self):
        # An operator who has to hand-edit this on a dark bench should find
        # something obvious, not a pickle or a packed int.
        LS.remember(146_520_000, "NFM", self.root)
        with open(os.path.join(self.root, "receiver", LS.FILENAME)) as fh:
            self.assertEqual(json.load(fh),
                             {"freq_hz": 146520000, "mode": "NFM"})


class ARefusalIsNotACrash(unittest.TestCase):
    """Every bad answer must read as "no memory", never as an exception and
    never as a bad tuning actually applied to the radio."""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.cfg = os.path.join(self.root, "receiver")
        os.makedirs(self.cfg, exist_ok=True)

    def write(self, text):
        with open(os.path.join(self.cfg, LS.FILENAME), "w") as fh:
            fh.write(text)

    def test_corrupt_json_is_no_memory(self):
        self.write("{not json at all")
        self.assertEqual(LS.load(self.root), (None, None))

    def test_a_truncated_write_is_no_memory(self):
        self.write('{"freq_hz": 1465200')
        self.assertEqual(LS.load(self.root), (None, None))

    def test_a_mode_this_radio_cannot_build_is_refused(self):
        self.write(json.dumps({"freq_hz": 146520000, "mode": "P25"}))
        self.assertEqual(LS.load(self.root), (None, None))

    def test_a_frequency_off_the_end_of_the_tuner_is_refused(self):
        for hz in (0, -1, 1, 99_000_000_000):
            self.write(json.dumps({"freq_hz": hz, "mode": "NFM"}))
            self.assertEqual(LS.load(self.root), (None, None), hz)

    def test_a_frequency_that_is_not_a_number_is_refused(self):
        self.write(json.dumps({"freq_hz": "146.520M", "mode": "NFM"}))
        self.assertEqual(LS.load(self.root), (None, None))

    def test_half_a_memory_is_no_memory(self):
        # BOTH OR NEITHER. A frequency with no mode would be restored onto
        # whatever mode the daemon happened to default to, which is the
        # half-right restore this module exists to avoid.
        self.write(json.dumps({"freq_hz": 146520000}))
        self.assertEqual(LS.load(self.root), (None, None))
        self.write(json.dumps({"mode": "NFM"}))
        self.assertEqual(LS.load(self.root), (None, None))

    def test_remembering_a_bad_station_writes_nothing(self):
        LS.remember(0, "NFM", self.root)
        LS.remember(146_520_000, "P25", self.root)
        self.assertEqual(LS.load(self.root), (None, None))

    def test_an_unwritable_root_is_survived_silently(self):
        # A read-only filesystem must cost the memory, not the radio.
        try:
            LS.remember(146_520_000, "NFM", "/proc/nonexistent-oasis")
        except Exception as exc:                            # noqa: BLE001
            self.fail("remember() raised on an unwritable root: %r" % (exc,))

    def test_the_mode_is_normalised_rather_than_rejected_on_case(self):
        LS.remember(146_520_000, "nfm", self.root)
        self.assertEqual(LS.load(self.root), (146_520_000, "NFM"))


class WhereAStartingReceiverTunes(unittest.TestCase):
    """choose() — the flag, then the memory, then the constant."""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.root, "receiver"), exist_ok=True)
        self.DEF = (146_520_000, "NFM")

    def choose(self, flag_hz=None, flag_mode=None):
        return LS.choose(flag_hz, flag_mode, self.DEF[0], self.DEF[1], self.root)

    def test_a_fresh_box_wakes_on_the_default(self):
        self.assertEqual(self.choose(), self.DEF)

    def test_a_remembered_station_beats_the_default(self):
        LS.remember(145_500_000, "NFM", self.root)
        self.assertEqual(self.choose(), (145_500_000, "NFM"))

    def test_the_flag_beats_a_remembered_station(self):
        # Somebody typing an instruction now outranks a recollection.
        LS.remember(145_500_000, "NFM", self.root)
        self.assertEqual(self.choose(flag_hz=162_550_000),
                         (162_550_000, "NFM"))

    def test_an_explicit_frequency_does_not_borrow_the_remembered_mode(self):
        # --freq names a STATION. Pairing it with the mode of a different one
        # is a worse guess than the default.
        LS.remember(144_200_000, "USB", self.root)
        self.assertEqual(self.choose(flag_hz=162_550_000),
                         (162_550_000, "NFM"))

    def test_a_mode_flag_alone_refines_the_remembered_frequency(self):
        LS.remember(144_200_000, "USB", self.root)
        self.assertEqual(self.choose(flag_mode="LSB"), (144_200_000, "LSB"))

    def test_a_mode_flag_alone_still_refines_the_default(self):
        self.assertEqual(self.choose(flag_mode="WFM"), (146_520_000, "WFM"))

    def test_a_corrupt_memory_falls_back_rather_than_failing_to_start(self):
        with open(os.path.join(self.root, "receiver", LS.FILENAME), "w") as fh:
            fh.write("{ruined")
        self.assertEqual(self.choose(), self.DEF)

    def test_both_flags_together_ignore_the_memory_entirely(self):
        LS.remember(144_200_000, "USB", self.root)
        self.assertEqual(self.choose(flag_hz=99_500_000, flag_mode="WFM"),
                         (99_500_000, "WFM"))


@unittest.skipUnless(HAVE_NUMPY, "the daemon and the chain need numpy (the system Python's)")
class TheDaemonWritesTheDialDown(unittest.TestCase):
    """daemon._remember() — read off the engine, after the engine has decided."""

    def setUp(self):
        self.root = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.root, "receiver"), exist_ok=True)

    def engine(self, hz, mode):
        class Chain:
            pass

        class Eng:
            pass

        c, e = Chain(), Eng()
        c.mode = mode
        e.chain = c
        e.tuned_hz = hz
        return e

    def test_it_records_what_the_engine_ended_up_on(self):
        from oasis.plugins.receiver import daemon as rxd
        # NOT what the request asked for: the engine may have clamped it.
        rxd._remember(self.engine(145_500_000, "NFM"), self.root)
        self.assertEqual(LS.load(self.root), (145_500_000, "NFM"))

    def test_a_daemon_with_no_root_writes_nothing_anywhere(self):
        # THE BUG THIS CLOSES, found by running the suite: the /tune tests in
        # tests/test_receiver_daemon.py drive the real handler, and while this
        # module defaulted its root they wrote a receiver-last-station.json
        # into the developer's own checkout. A Server built without a root does
        # not know which station it is, and silence is the right answer.
        from oasis.plugins.receiver import daemon as rxd
        rxd._remember(self.engine(145_500_000, "NFM"), None)
        self.assertEqual(LS.load(self.root), (None, None))

    def test_a_broken_engine_does_not_take_the_radio_down(self):
        from oasis.plugins.receiver import daemon as rxd

        class Exploding:
            @property
            def tuned_hz(self):
                raise RuntimeError("engine is mid-restart")

        try:
            rxd._remember(Exploding(), self.root)
        except Exception as exc:                            # noqa: BLE001
            self.fail("_remember() raised: %r" % (exc,))

    def test_tune_mode_and_window_are_the_three_places_it_is_called(self):
        # A TRIPWIRE ON THE WIRING. The store is worthless if nothing calls it,
        # and a future handler that changes the dial without recording it would
        # otherwise only show up as "my radio forgot where it was".
        import inspect
        from oasis.plugins.receiver import daemon as rxd
        src = inspect.getsource(rxd.Handler.do_POST)
        self.assertEqual(src.count("_remember(eng,"), 3, src)      # /window moves the dial when it falls outside

    def test_the_real_entry_point_supplies_the_root(self):
        # The counterpart to the test above: recording is wired, and the daemon
        # that matters is the one that actually passes a station in.
        import inspect
        from oasis.plugins.receiver import daemon as rxd
        self.assertIn("repo_root", inspect.signature(rxd.serve).parameters)
        # 2.x: the entry point is the plugin's __main__, and the root is the
        # station's data directory.
        import oasis.plugins.receiver.__main__ as entry
        with open(entry.__file__) as fh:
            self.assertIn("repo_root=root", fh.read())


@unittest.skipUnless(HAVE_NUMPY, "the daemon and the chain need numpy (the system Python's)")
class TheModeListDoesNotDriftFromTheRadio(unittest.TestCase):
    """A TRIPWIRE, not a copy that hopes.

    last_station.py is on the daemon's STARTUP path and must import on a box
    with no numpy, so it cannot import chain.py (which pulls dsp and numpy) to
    ask what modes exist. It therefore carries its own tuple -- and this test is
    the price of that, failing the moment chain.MODES gains or loses one.
    """

    def test_it_knows_exactly_the_modes_the_chain_can_build(self):
        from oasis.plugins.radio import chain
        self.assertEqual(sorted(LS.MODES), sorted(chain.MODES))


if __name__ == "__main__":
    unittest.main()


# -- a start the radio can reach (2026-10-19: 46.875 MHz on a 70 MHz Pluto) --------------

def test_a_start_inside_the_range_stays():
    assert LS.reachable(147_080_000, "NFM", 70_000_000, 6_000_000_000, 146_520_000) == (147_080_000, "NFM", False)


def test_a_start_outside_goes_to_the_calling_frequency_in_nfm():
    assert LS.reachable(46_875_000, "WFM", 70_000_000, 6_000_000_000, 145_000_000) == (145_000_000, "NFM", True)
    assert LS.reachable(7_000_000_000, "USB", 70_000_000, 6_000_000_000, 146_520_000) == (146_520_000, "NFM", True)


def test_a_radio_without_the_calling_frequency_takes_its_nearest_edge():
    # A stock AD9363 Pluto: 325 MHz - 3.8 GHz, no 2 m.
    assert LS.reachable(46_875_000, "WFM", 325_000_000, 3_800_000_000, 146_520_000) == (325_000_000, "NFM", True)
