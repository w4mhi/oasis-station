"""plugins/radio/engine.py -- lifecycle, tuning and the watchdog.

NO DONGLE AND NO WAITING. The subprocess and the clock are both injected, so
the stall-and-respawn path -- the one that exists because this station has twice
been fooled by a dead radio inside a healthy process -- is tested in
milliseconds against a fake that simply stops delivering.
"""
import pytest  # noqa: E402

# The DSP runs on the system Python with Debian's python3-numpy; the project
# venv has none, so these run where numpy is (the Pi, a numpy venv) and skip here.
pytest.importorskip("numpy")

import threading
import time
import unittest

try:
    import numpy as np
    HAVE_NUMPY = True
except ImportError:                                   # pragma: no cover
    HAVE_NUMPY = False

if HAVE_NUMPY:
    from oasis.plugins.radio import engine as E
    from oasis.plugins.radio import sources

from oasis.common import sdr


@pytest.fixture(autouse=True)
def every_dongle_present(monkeypatch):
    # These are about the command line pinning the dongle: every serial resolves
    # to itself (that an absent one is refused: test_radio_sources.py).
    monkeypatch.setattr(sdr, "device_args", lambda serial, enumerate=None: ["-d", str(serial)])


class ChunkStream:
    """A pipe that hands back short reads, like the real thing."""

    def __init__(self, data, chunk=4096):
        self._data, self._pos, self._chunk = data, 0, chunk
        self.closed = False

    def read(self, n):
        if self.closed:
            return b""
        take = min(n, self._chunk, len(self._data) - self._pos)
        if take <= 0:
            return b""
        out = self._data[self._pos:self._pos + take]
        self._pos += take
        return out

    def readline(self):
        # The real stderr is line-oriented; the fake must be too, or the test
        # exercises a shape the engine never meets.
        out = b""
        while True:
            ch = self.read(1)
            if not ch:
                return out
            out += ch
            if ch == b"\n":
                return out

    def close(self):
        self.closed = True


class SilentStream:
    """A pipe that never delivers and never ends -- the rtl_fm-parks case."""

    def __init__(self):
        self._gate = threading.Event()
        self.closed = False

    def read(self, n):
        self._gate.wait()
        return b""

    def close(self):
        self.closed = True
        self._gate.set()


class FakeProc:
    def __init__(self, stdout, stderr=None):
        self.stdout = stdout
        self.stderr = stderr or ChunkStream(b"")
        self.terminated = False
        self.killed = False

    def terminate(self):
        self.terminated = True
        self.stdout.close()

    def kill(self):
        self.killed = True
        self.stdout.close()

    def wait(self, timeout=None):
        return 0


@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
class ArgvTests(unittest.TestCase):
    def test_serial_pins_the_dongle(self):
        # Without -d, librtlsdr takes index 0, which on this station is ADS-B's.
        argv = E.build_argv("00000031", 145_500_000, 1_200_000)
        self.assertIn("-d", argv)
        self.assertEqual(argv[argv.index("-d") + 1], "00000031")

    def test_auto_gain_omits_the_flag_entirely(self):
        # `-g auto` parses through atof() as 0.0 dB and costs three quarters of
        # the level. Omission is the only way to ask for real AGC.
        self.assertNotIn("-g", E.build_argv("s", 1, 1_200_000, gain="auto"))
        self.assertNotIn("-g", E.build_argv("s", 1, 1_200_000, gain=""))
        self.assertNotIn("-g", E.build_argv("s", 1, 1_200_000, gain=None))

    def test_numeric_gain_is_passed_through(self):
        argv = E.build_argv("s", 1, 1_200_000, gain="30")
        self.assertEqual(argv[argv.index("-g") + 1], "30")

    def test_ppm_only_when_asked(self):
        self.assertNotIn("-p", E.build_argv("s", 1, 1_200_000, ppm=0))
        self.assertIn("-p", E.build_argv("s", 1, 1_200_000, ppm=12))


@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
class ReadExactTests(unittest.TestCase):
    def test_assembles_a_block_from_short_reads(self):
        # THE BUG THIS PREVENTS: one raw read returns what the 64 KB pipe holds,
        # not the 128 KB asked for. Treating that as EOF truncated a live
        # capture to 12 blocks of an expected 293.
        want = 40_000
        s = ChunkStream(b"x" * want, chunk=1000)
        self.assertEqual(len(E.read_exact(s, want)), want)

    def test_short_at_genuine_end_of_stream(self):
        s = ChunkStream(b"x" * 10, chunk=4)
        self.assertEqual(len(E.read_exact(s, 100)), 10)


@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
class SubscriberTests(unittest.TestCase):
    def test_drops_the_oldest_and_counts_it(self):
        # Bounded so a browser that stops draining cannot grow a queue until the
        # Pi runs out of memory; oldest-first because stale audio is worthless.
        sub = E.Subscriber(maxlen=3)
        for i in range(5):
            sub.push(i)
        self.assertEqual(sub.dropped, 2)
        self.assertEqual(sub.get(timeout=0.01), 2)

    def test_get_times_out_rather_than_blocking_forever(self):
        # A caller that cannot be woken is a connection that cannot be closed.
        t0 = time.monotonic()
        self.assertIsNone(E.Subscriber().get(timeout=0.05))
        self.assertLess(time.monotonic() - t0, 1.0)


@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
class TuningTests(unittest.TestCase):
    def _engine(self):
        return E.Engine(serial="0001", center_hz=145_500_000,
                        spawn=lambda argv: FakeProc(ChunkStream(b"")))

    def test_inside_the_window_moves_only_the_rotator(self):
        # The cheap kind: no dongle touched, no mute, effective next block.
        eng = self._engine()
        self.assertFalse(eng.tune(145_800_000))
        self.assertEqual(eng.center_hz, 145_500_000)
        self.assertAlmostEqual(eng.chain.shift_hz, 300_000.0)

    def test_outside_the_window_retunes_the_front_end(self):
        eng = self._engine()
        self.assertTrue(eng.tune(146_800_000))
        self.assertEqual(eng.center_hz, 146_800_000)
        self.assertAlmostEqual(eng.chain.shift_hz, 0.0)

    def test_window_edges_are_inclusive_and_symmetric(self):
        eng = self._engine()
        lo, hi = eng.window
        self.assertEqual(hi - lo, eng.sample_rate)
        self.assertFalse(eng.tune(int(hi)))          # the edge is still inside

    def test_outside_the_tuner_is_refused(self):
        eng = self._engine()
        with self.assertRaises(ValueError):
            eng.tune(10_000_000)
        with self.assertRaises(ValueError):
            eng.tune(2_000_000_000)

    def test_the_window_starts_where_the_operator_says(self):
        # A tune out of the window chooses the edges itself; the operator wanted 123.850 as the lower one.
        eng = self._engine()
        self.assertTrue(eng.set_window(145_000_000))
        self.assertEqual(eng.window, (145_000_000, 145_000_000 + eng.sample_rate))
        self.assertFalse(eng.set_window(145_000_000))            # already there

    def test_a_new_window_keeps_the_dial_when_it_still_holds_it(self):
        eng = self._engine()
        eng.tune(145_800_000)
        eng.set_window(145_300_000)
        self.assertEqual(eng.tuned_hz, 145_800_000)
        self.assertAlmostEqual(eng.chain.shift_hz, 145_800_000 - eng.center_hz)

    def test_a_new_window_without_the_dial_puts_it_on_the_edge_asked(self):
        eng = self._engine()
        eng.set_window(150_000_000)
        self.assertEqual(eng.tuned_hz, 150_000_000)
        self.assertAlmostEqual(eng.chain.shift_hz, 150_000_000 - eng.center_hz)

    def test_a_window_the_radio_cannot_stand_in_is_refused(self):
        eng = self._engine()
        before = eng.window
        for lo in (10_000_000, 1_766_000_000):                   # the middle of it is where the radio tunes
            with self.assertRaises(ValueError):
                eng.set_window(lo)
        self.assertEqual(eng.window, before)

    def test_a_new_window_restarts_a_running_source(self):
        spawned = []

        def spawn(argv):
            spawned.append(list(argv))
            return FakeProc(SilentStream())

        eng = E.Engine(serial="0001", center_hz=145_500_000, spawn=spawn, clock=lambda: 1000.0)
        eng.start()
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and len(spawned) < 1:
            time.sleep(0.01)
        eng.set_window(150_000_000)
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and len(spawned) < 2:
            time.sleep(0.01)
        want = eng.argv()
        eng.stop()
        self.assertEqual(spawned[-1], want)
        self.assertEqual(len(spawned), 2)


@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
class SpectrumTests(unittest.TestCase):
    def test_the_spectrum_is_made_at_most_every_analysis_period(self):
        """The engine keeps state; it does not pace frames (daemon.py does, at 10 a second).

        A spectrum per block cost the Pluto's 37 blocks a second about a quarter of a
        core on .17 (2026-10-19) for frames nobody drew, MONITOR and SCAN with it. So it
        is made at most every ANALYSIS_S, just under the frame period: an RTL-SDR's blocks
        come in pairs (9 ms, then ~106 ms: librtlsdr's bursts), and each pair still keeps
        one spectrum, the ~9 distinct moments a second it ever had.
        """
        now = [0.0]
        eng = E.Engine(serial="s", clock=lambda: now[0],
                       spawn=lambda argv: FakeProc(ChunkStream(b"")))
        raw = np.zeros(E.BLOCK_SAMPLES * 2, dtype=np.uint8)
        for gap in (0.009, 0.106) * 10:                # bunched, as the RTL-SDR delivers them
            now[0] += gap
            eng._process(raw, now[0])
        self.assertEqual(eng.spectrum_seq, 11)         # the first block, then one a pair
        self.assertEqual(eng.spectrum.size, E.SPECTRUM_FFT)
        seq = eng.spectrum_seq
        for _ in range(37):                            # one second of the Pluto: a block every 27 ms
            now[0] += 0.0273
            eng._process(raw, now[0])
        self.assertIn(eng.spectrum_seq - seq, (9, 10))
        now[0] -= 5.0                                  # a clock set back never stops the spectrum
        eng._process(raw, now[0])
        self.assertEqual(eng._analysed_at, now[0])


@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
class SquelchTests(unittest.TestCase):
    def test_a_shut_squelch_fades_to_silence_and_keeps_the_timing(self):
        """Muted, not dropped -- and now not cut either.

        The first blocks after the threshold rises still carry the hold and
        the fade; only once both have run does the block become true silence,
        and it stays full length the whole time.
        """
        eng = E.Engine(serial="s", spawn=lambda argv: FakeProc(ChunkStream(b"")))
        sub = eng.subscribe()
        raw = (np.random.default_rng(3)
               .integers(0, 256, size=E.BLOCK_SAMPLES * 2, dtype=np.uint8))
        eng._process(raw, 0.0)
        _, first = sub.get(timeout=0.1)
        eng.set_squelch_db(40)               # 40 dB over the noise: noise never reaches it
        blocks = []
        for i in range(6):                   # 328 ms > 80 ms hold + 125 ms fade
            eng._process(raw, 0.0)
            blocks.append(sub.get(timeout=0.1)[1])
        self.assertGreater(float(np.abs(blocks[0]).max()), 0.0,
                           "the hold must carry audio past the moment it drops")
        # Within ONE sample, not equal: 65536 / 25 is 2621.44, so the decimator
        # carries its remainder and alternates 2621 and 2622 on its own.
        self.assertTrue(all(abs(b.size - first.size) <= 1 for b in blocks))
        self.assertEqual(float(np.abs(blocks[-1]).max()), 0.0)
        self.assertFalse(eng.status()["squelch_open"])

    def test_the_chain_is_told_the_channels_noise(self):
        """What AM's and SSB's level is held against: the floor on the chain's scale, 0 until known."""
        eng = E.Engine(serial="s", spawn=lambda argv: FakeProc(ChunkStream(b"")))
        raw = (np.random.default_rng(3)
               .integers(0, 256, size=E.BLOCK_SAMPLES * 2, dtype=np.uint8))
        eng._process(raw, 0.0)
        self.assertEqual(eng.chain.noise, 0.0)
        eng._process(raw, 1.0)
        self.assertAlmostEqual(20 * np.log10(eng.chain.noise), eng.channel_dbfs, delta=3.0)

    def test_dmr_is_never_muted(self):
        """DSD-FME finds its own frames: a squelch set high still lets DMR's discriminator through."""
        eng = E.Engine(serial="s", mode="DMR", spawn=lambda argv: FakeProc(ChunkStream(b"")))
        sub = eng.subscribe()
        raw = (np.random.default_rng(3)
               .integers(0, 256, size=E.BLOCK_SAMPLES * 2, dtype=np.uint8))
        eng.set_squelch_db(40)
        blocks = []
        for _ in range(6):
            eng._process(raw, 0.0)
            blocks.append(sub.get(timeout=0.1)[1])
        self.assertGreater(float(np.abs(blocks[-1]).max()), 0.0)
        self.assertEqual(eng.chain.deemphasis, None)


    def test_the_squelch_is_db_over_the_noise(self):
        eng = E.Engine(serial="s", spawn=lambda argv: FakeProc(ChunkStream(b"")))
        raw = (np.random.default_rng(5).integers(0, 256, size=E.BLOCK_SAMPLES * 2, dtype=np.uint8))
        for _ in range(30):
            eng._process(raw, 0.0)
        st = eng.status()
        self.assertEqual(st["squelch_db"], 0)
        self.assertEqual(st["squelch_dbfs"], E.SQUELCH_OPEN_FLOOR)          # 0 dB: fully open
        self.assertIsNotNone(st["floor_db"])
        self.assertLess(st["over_db"], 3.0)                                  # the dial on noise
        eng.set_squelch_db(10)
        eng._process(raw, 0.0)
        # 10 dB over the noise, carried to the channel's dBFS.
        self.assertAlmostEqual(eng.squelch_dbfs - (eng.floor_db + eng._offset), 10.0, places=3)
        self.assertGreater(eng.squelch_dbfs, eng.channel_dbfs)              # shut on noise
        for bad in (-2, 7, 42, True, "10"):
            with self.assertRaises(ValueError):
                eng.set_squelch_db(bad)
        self.assertLessEqual(st["input_dbfs"], 0.0)                          # the highest sample, never over full scale

    def test_a_gain_change_reaches_the_sdr(self):
        eng = E.Engine(serial="s", spawn=lambda argv: FakeProc(ChunkStream(b"")))
        eng.set_gain("30")
        self.assertEqual(eng._source.gain, "30")
        self.assertIn("30", eng.argv())                                      # rtl_sdr -g 30

    def test_oasis_auto_steps_a_live_source_off_the_block_thread(self):
        class Live(sources.RtlSource):
            auto_range = (0, 60)
            def __init__(self):
                super().__init__(serial="s")
                self.auto_db, self.wrote = None, []
            def set_gain_live(self, db):
                self.auto_db = db
                self.wrote.append(db)
                return True
        src = Live()
        eng = E.Engine(source=src, serial="s", gain="auto", auto_gain=True,
                       spawn=lambda argv: FakeProc(ChunkStream(b"")))
        self.assertEqual(src.auto_db, 40)
        self.assertEqual(eng.status()["gain_db"], 40)
        raw = np.full(E.BLOCK_SAMPLES * 2, 128, dtype=np.uint8)
        raw[::2] = 255                                                       # half the samples on the rail
        eng._process(raw, 0.0)
        deadline = time.monotonic() + 2
        while not src.wrote and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(src.wrote, [37])
        self.assertEqual(eng.status()["gain_db"], 37)
        eng.set_gain("20")                                                   # a number: AUTO lets go
        self.assertIsNone(src.auto_db)
        self.assertEqual(eng.status()["gain_db"], 20.0)

    def test_without_auto_gain_the_radio_keeps_its_own_agc(self):
        eng = E.Engine(serial="s", gain="auto", spawn=lambda argv: FakeProc(ChunkStream(b"")))
        self.assertIsNone(eng.status()["gain_db"])

    def test_overload_counts_samples_on_the_rail(self):
        eng = E.Engine(serial="s", spawn=lambda argv: FakeProc(ChunkStream(b"")))
        raw = np.full(E.BLOCK_SAMPLES * 2, 128, dtype=np.uint8)
        raw[:20] = 254                                                       # near the top: not clipping
        eng._process(raw, 0.0)
        self.assertEqual(eng.input_clip_pct, 0.0)
        raw[:20] = 255                                                       # on the rail
        raw[20:40] = 0
        eng._process(raw, 0.0)
        self.assertAlmostEqual(eng.input_clip_pct, 100.0 * 40 / raw.size, places=6)

    def test_monitor_hears_every_spectrum(self):
        eng = E.Engine(serial="s", spawn=lambda argv: FakeProc(ChunkStream(b"")))
        got = []
        eng.on_spectrum = lambda spec, center, span, floor: got.append((spec.size, center, span, floor is not None))
        eng._process(np.zeros(E.BLOCK_SAMPLES * 2, dtype=np.uint8) + 127, 0.0)
        self.assertEqual(got, [(E.SPECTRUM_FFT, eng.center_hz, eng.sample_rate, True)])


@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
class NeverAnsweredIsNotHealthy(unittest.TestCase):
    """.46, 2026-09-28: RADIO read "RECEIVING - PLUTO" for two hours with the
    radio not on the network at all.

    stalled_for() returns None when no block has ever arrived, and status()
    turned that into stalled:false -- the same answer it gives a working radio.
    running:true and stalled:false was the whole of what the card consulted, so
    a radio that had delivered nothing since boot read as receiving. blocks:0
    and channel_dbfs:-120.0 both knew and neither was being asked.
    """

    def test_a_fresh_engine_has_seen_nothing(self):
        eng = E.Engine(serial="s", spawn=lambda a: FakeProc(ChunkStream(b"")))
        st = eng.status()
        self.assertFalse(st["data_seen"],
                         "no block has arrived, so data_seen must be False")
        self.assertFalse(st["stalled"],
                         "stalled stays False -- it means went quiet, and this "
                         "radio never spoke; that is why data_seen exists")
        self.assertEqual(st["blocks"], 0)

    def test_it_turns_true_with_the_first_block_and_stays(self):
        eng = E.Engine(serial="s", spawn=lambda a: FakeProc(ChunkStream(b"")))
        eng.last_block_at = eng._clock()
        self.assertTrue(eng.status()["data_seen"])

    def test_the_two_silences_are_told_apart(self):
        # A radio that spoke and stopped is STALLED. A radio that never spoke
        # is not, and the pair of fields is what separates them.
        now = [1000.0]
        eng = E.Engine(serial="s", clock=lambda: now[0],
                       spawn=lambda a: FakeProc(ChunkStream(b"")))
        eng.last_block_at = now[0]
        now[0] += E.STALL_SECONDS + 1
        st = eng.status()
        self.assertTrue(st["stalled"], "spoke then went quiet")
        self.assertTrue(st["data_seen"], "and it did speak once")


@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
class ReassignmentTests(unittest.TestCase):
    """The dongle can change under a running daemon, and usually does.

    The unit is started by the installer; the operator assigns a tuner
    afterwards. A serial read once at startup is therefore wrong the first time,
    every time -- which is exactly what happened on pi5draws: STATION showed the
    dongle linked to the receiver while the card sat on "No tuner assigned" and
    nothing in any log said why.
    """

    def _engine(self, spawned):
        def spawn(argv):
            spawned.append(argv)
            return FakeProc(ChunkStream(b""))
        return E.Engine(serial=None, spawn=spawn)

    def test_setting_a_serial_reports_the_change(self):
        eng = self._engine([])
        self.assertTrue(eng.set_serial("00000031"))
        self.assertEqual(eng.serial, "00000031")
        self.assertFalse(eng.set_serial("00000031"), "no change is not a change")

    def test_an_empty_serial_means_none(self):
        # "" and None are the same absence; two spellings would be two states.
        eng = E.Engine(serial="0001", spawn=lambda a: FakeProc(ChunkStream(b"")))
        self.assertTrue(eng.set_serial(""))
        self.assertIsNone(eng.serial)

    def test_the_new_serial_reaches_the_command_line(self):
        # The whole point: -d must name the dongle the operator assigned, not
        # the one that was assigned when the process happened to start.
        spawned = []
        eng = self._engine(spawned)
        eng.start()
        for _ in range(100):
            if spawned:
                break
            time.sleep(0.01)
        eng.set_serial("00000031")
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not any("00000031" in a for a in spawned):
            time.sleep(0.02)
        eng.stop()
        self.assertTrue(any("00000031" in argv for argv in spawned),
                        f"the new serial never reached rtl_sdr: {spawned}")


@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
class LifecycleTests(unittest.TestCase):
    def test_blocks_are_read_and_audio_reaches_a_subscriber(self):
        raw = (np.random.default_rng(5)
               .integers(0, 256, size=E.BLOCK_SAMPLES * 2 * 3, dtype=np.uint8)
               .tobytes())
        procs = []

        def spawn(argv):
            p = FakeProc(ChunkStream(raw, chunk=7000))
            procs.append(p)
            return p

        eng = E.Engine(serial="0001", spawn=spawn)
        sub = eng.subscribe()
        eng.start()
        got = [sub.get(timeout=2.0) for _ in range(3)]
        eng.stop()
        self.assertTrue(all(g is not None for g in got))
        rate, audio = got[0]
        self.assertEqual(rate, 48_000)
        self.assertGreater(audio.size, 0)
        self.assertGreaterEqual(eng.blocks, 3)

    def test_a_silent_source_is_killed_and_respawned(self):
        # THE POINT OF THE WHOLE DESIGN. The pipe stays open and the process
        # looks perfectly healthy; only the absence of data gives it away.
        now = [1000.0]
        spawned = []

        def spawn(argv):
            p = FakeProc(SilentStream())
            spawned.append(p)
            return p

        eng = E.Engine(serial="0001", spawn=spawn, clock=lambda: now[0])
        eng.start()
        for _ in range(100):                      # wait for the first spawn
            if spawned:
                break
            time.sleep(0.01)
        self.assertEqual(len(spawned), 1)
        self.assertFalse(spawned[0].terminated)

        now[0] += E.STALL_SECONDS + 1             # the source goes quiet
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and len(spawned) < 2:
            now[0] += 0.5                          # let the backoff elapse too
            time.sleep(0.02)
        eng.stop()
        self.assertTrue(spawned[0].terminated, "the stalled source was not ended")
        self.assertGreaterEqual(len(spawned), 2, "no replacement was spawned")
        self.assertIn("no data", (eng.last_error or ""))

    def test_restarts_counts_a_source_that_failed_never_one_the_engine_ended(self):
        # A retune out of the window was counted twice (113 in 80 min of tuning on .46, 2026-11-16).
        now = [1000.0]
        spawned = []

        def spawn(argv):
            p = FakeProc(SilentStream())
            spawned.append(p)
            return p

        def until(n):
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline and len(spawned) < n:
                now[0] += 0.5                      # the backoff elapses
                time.sleep(0.02)
            self.assertEqual(len(spawned), n)

        eng = E.Engine(serial="0001", spawn=spawn, clock=lambda: now[0])
        eng.start()
        until(1)
        self.assertTrue(eng.tune(int(eng.window[1]) + 1_000_000))
        until(2)
        self.assertEqual(eng.restarts, 0)
        now[0] += E.STALL_SECONDS + 1             # this one goes quiet by itself
        until(3)
        eng.stop()
        self.assertEqual(eng.restarts, 1)

    def test_a_retune_does_not_wait_the_failures_backoff(self):
        # Every tune out of the window was 2 s of silence before the source was even started again.
        spawned = []

        def spawn(argv):
            p = FakeProc(SilentStream())
            spawned.append(p)
            return p

        eng = E.Engine(serial="0001", spawn=spawn, clock=lambda: 1000.0)     # the clock never moves
        eng.start()
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and len(spawned) < 1:
            time.sleep(0.01)
        eng.tune(int(eng.window[1]) + 1_000_000)
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and len(spawned) < 2:
            time.sleep(0.01)
        eng.stop()
        self.assertEqual(len(spawned), 2)

    def test_a_retune_while_the_source_is_starting_is_not_lost(self):
        # The source started for the first retune would run on, at a centre the engine has left.
        gate, argvs, spawned = threading.Event(), [], []

        def spawn(argv):
            argvs.append(list(argv))
            if len(argvs) == 2:
                gate.wait(5)                                  # the second start takes its time
            p = FakeProc(SilentStream())
            spawned.append(p)
            return p

        def until(what):
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline and not what():
                time.sleep(0.01)
            self.assertTrue(what())

        eng = E.Engine(serial="0001", spawn=spawn, clock=lambda: 1000.0)
        eng.start()
        until(lambda: len(spawned) == 1)
        eng.tune(int(eng.window[1]) + 1_000_000)
        until(lambda: len(argvs) == 2)
        eng.tune(int(eng.window[1]) + 1_000_000)              # again, while the second is starting
        gate.set()
        until(lambda: len(spawned) == 3)
        want = eng.argv()
        eng.stop()
        self.assertTrue(spawned[1].terminated, "the source started for the old centre was left running")
        self.assertEqual(argvs[2], want)
        self.assertEqual(eng.restarts, 0)

    def test_status_reports_the_stall_rather_than_hiding_it(self):
        now = [500.0]
        eng = E.Engine(serial="0001", clock=lambda: now[0],
                       spawn=lambda argv: FakeProc(SilentStream()))
        self.assertIsNone(eng.status()["stalled_for"])
        eng.last_block_at = now[0]
        now[0] += E.STALL_SECONDS + 2
        st = eng.status()
        self.assertTrue(st["stalled"])
        self.assertGreater(st["stalled_for"], E.STALL_SECONDS)

    def test_stop_closes_before_terminating(self):
        # A producer left writing into an undrained pipe never exits.
        p = FakeProc(ChunkStream(b""))
        eng = E.Engine(serial="0001", spawn=lambda argv: p)
        eng.start()
        time.sleep(0.1)
        eng.stop()
        self.assertTrue(p.stdout.closed)
        self.assertFalse(eng.status()["running"])


if __name__ == "__main__":
    unittest.main()


class TestHowDeemphasisStarts(unittest.TestCase):
    def test_on_unless_asked_and_kept_across_a_mode_change(self):
        spawn = lambda a: FakeProc(ChunkStream(b""))
        self.assertTrue(E.Engine(serial="s", spawn=spawn).status()["deemphasis"])
        eng = E.Engine(serial="s", spawn=spawn, deemphasis=False)       # RADIO's receiver starts flat
        self.assertFalse(eng.status()["deemphasis"])
        eng.set_deemphasis(True)
        self.assertTrue(eng.status()["deemphasis"])


@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
class TestRdsOnlyTheDialsStation(unittest.TestCase):
    def _engine(self, view):
        eng = E.Engine(serial="s", center_hz=102_600_000, spawn=lambda a: FakeProc(ChunkStream(b"")))
        eng.tune(102_700_000)
        eng.rds.view = lambda: view
        eng._rds_key = (eng.chain.mode, 102_700_000)
        return eng

    def test_a_neighbours_text_is_held_back_but_its_alarm_comes_through_named(self):
        song = {"state": "decoding", "pty": 6, "rt": "Classic Rock"}
        eng = self._engine(song)
        eng.rds_centred, eng.rds_from_hz = False, 102_500_000
        self.assertEqual(eng._rds_view()["state"], "none")
        eng.rds.view = lambda: {**song, "pty": 31, "rt": "Leave the valley now"}
        v = eng._rds_view()
        self.assertEqual((v["state"], v["from_hz"]), ("decoding", 102_500_000))
        eng.rds_centred = True
        self.assertEqual(eng._rds_view()["from_hz"], 102_700_000)

    def test_a_retune_decodes_nothing_until_it_settles(self):
        eng = self._engine({"state": "none"})
        eng.rds_centred = True
        self.assertFalse(eng._feed_rds(None, "WFM", 102_700_000, 10.0))       # the retune: old samples in flight
        self.assertFalse(eng.rds_centred)
        self.assertFalse(eng._feed_rds(None, "WFM", 102_700_000, 10.5))
        self.assertTrue(eng._feed_rds(None, "WFM", 102_700_000, 11.1))

    def test_right_after_a_tune_the_old_station_is_never_reported(self):
        eng = self._engine({"state": "decoding", "pty": 31, "rt": "the old station's"})
        eng.rds_centred = True
        eng.tune(102_900_000)                                                # no block processed here yet
        self.assertEqual(eng._rds_view()["state"], "none")


def test_the_iq_subscribers_get_the_tuned_channel_at_its_rate():
    """Satellites' LRPT records it: in WFM the 240 kHz IF, a fifth of the front end's samples."""
    eng = E.Engine(serial="s", mode="WFM", spawn=lambda argv: FakeProc(ChunkStream(b"")))
    sub = eng.subscribe_iq()
    raw = np.random.default_rng(5).integers(0, 256, size=E.BLOCK_SAMPLES * 2, dtype=np.uint8)
    eng._process(raw, 0.0)
    rate, iq = sub.get(timeout=0.1)
    assert rate == 240_000 and iq.dtype == np.complex64 and abs(iq.size - E.BLOCK_SAMPLES // 5) <= 1
    eng.unsubscribe_iq(sub)
    eng._process(raw, 0.0)
    assert sub.get(timeout=0.05) is None
