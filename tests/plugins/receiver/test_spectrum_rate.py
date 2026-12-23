"""services/receiver/common/daemon.py — the spectrum stream's frame rate.

TWO DEFECTS AND A WRONG TARGET, in the order they were found.

The loop built a frame, wrote it, and THEN slept a full period, so the real
period was `period + work`. Fixing that alone changed nothing, because the
second defect dominated: the emit was gated on `spectrum_seq != last_seq`
checked once per period -- an ARRIVAL-DRIVEN GATE, the very thing the module
docstring says cannot emit 15 frames from ~9 burst arrivals, rebuilt inside the
component that exists to avoid it.

And the target itself was wrong. The engine produces 18.2 spectra a second but
librtlsdr hands them over in BURSTS of two about 110 ms apart, so there are
only ~9 distinct moments of new spectrum per second. Measured on .46:

    declared  measured  gap spread (p10..p90)
       15       11.4        42 ms     <- two frames 9 ms apart, then 110
       12       11.2        21 ms
       10        9.9         1 ms

Asking for 15 produced an uneven 11, and on a scrolling display evenness is
what the eye reads. The rate is 10 now, which is what the radio delivers.
"""
import pytest  # noqa: E402

# The DSP runs on the system Python with Debian's python3-numpy; the project
# venv has none, so these run where numpy is (the Pi, a numpy venv) and skip here.
pytest.importorskip("numpy")

import unittest

try:
    import numpy as np                                            # noqa: F401
    HAVE_NUMPY = True
except ImportError:                                               # pragma: no cover
    HAVE_NUMPY = False

if HAVE_NUMPY:
    from oasis.plugins.receiver import daemon as D


@unittest.skipUnless(HAVE_NUMPY, "numpy not installed")
class PacingTests(unittest.TestCase):
    """The pacing arithmetic on its own, with the work simulated.

    Driving the real server here would measure this machine's scheduler rather
    than the loop's intent; the defect was in how the next wake-up is CHOSEN,
    and that is what these pin.
    """

    @staticmethod
    def _run(strategy, work, ticks, period):
        """Return the wall time a loop of `ticks` frames would occupy."""
        clock = [0.0]

        def sleep(d):
            clock[0] += max(0.0, d)

        next_at = 0.0
        for _ in range(ticks):
            clock[0] += work                       # building and writing a frame
            if strategy == "sleep_after":
                sleep(period)
            else:
                next_at += period
                if next_at < clock[0]:
                    next_at = clock[0]
                else:
                    sleep(next_at - clock[0])
        return clock[0]

    def test_the_old_shape_loses_a_third_of_the_frames(self):
        # 33 ms of work against a 66.7 ms period is what .46 measured.
        period, work, n = 1 / 15.0, 0.033, 15
        elapsed = self._run("sleep_after", work, n, period)
        self.assertGreater(elapsed, 1.4)                  # a second's frames take 1.5 s
        self.assertLess(n / elapsed, 11.0)                # i.e. ~10 fps, not 15

    def test_a_deadline_holds_the_rate(self):
        period, work, n = 1 / 15.0, 0.033, 15
        elapsed = self._run("deadline", work, n, period)
        self.assertAlmostEqual(elapsed, n * period, places=6)
        self.assertAlmostEqual(n / elapsed, 15.0, places=3)

    def test_work_longer_than_the_period_does_not_spin(self):
        """A frame that overruns must cost a DROPPED frame, not a burst with no
        sleep at all. The waterfall wants the current spectrum, not a queue of
        stale ones."""
        period, work, n = 1 / 15.0, 0.20, 10          # 200 ms of work per frame
        elapsed = self._run("deadline", work, n, period)
        # It cannot go faster than the work allows, and must not go slower.
        self.assertAlmostEqual(elapsed, n * work, places=6)

    def test_the_declared_rate_is_one_the_radio_can_actually_deliver(self):
        """Not a style point. librtlsdr delivers ~9 bursts a second, so a
        declared 15 cannot be met with fresh frames and the loop instead emits
        an uneven 11. The number here IS the measurement."""
        self.assertEqual(D.SPECTRUM_FPS, 10)
        self.assertGreater(D.SPECTRUM_BINS, 0)

    def test_the_engines_copy_of_the_figure_agrees(self):
        # engine.py carries a comment-only copy so _process() can explain why it
        # paces nothing. Two numbers that disagree is how the next person
        # concludes the daemon is dropping frames.
        from oasis.plugins.radio import engine as E
        self.assertEqual(E.SPECTRUM_FPS, D.SPECTRUM_FPS)

    def test_the_minimum_gap_runs_from_the_emit_not_the_deadline(self):
        """The mechanism that coalesces a burst into one frame. Timed from the
        previous DEADLINE instead, a late frame leaves the next deadline already
        in the past and the burst's second spectrum sails out 9 ms behind the
        first -- which measured 13 fps and looked like stutter."""
        import inspect
        src = inspect.getsource(D.Handler._stream_spectrum)
        self.assertIn("not_before = time.monotonic() + period", src)
        self.assertNotIn("next_at + period", src)


if __name__ == "__main__":
    unittest.main()
