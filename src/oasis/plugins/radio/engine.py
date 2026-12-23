"""The running receiver: owns the source process, reads blocks, drives the
chain, and hands audio and spectrum to subscribers. No HTTP (daemon.py does that).

Three traps: a raw pipe read returns what is there, not what was asked
(read_exact); close the pipes before waiting, or a producer writing into an
undrained pipe never exits; and never trust systemd for liveness (rtl_fm can
park at 0% CPU while "active"), so a stall is the time since the last block.
"""
import subprocess
import threading
import time
from collections import deque

import numpy as np

from oasis.plugins.radio import autogain
from oasis.plugins.radio import chain as chain_mod
from oasis.plugins.radio import dsp
from oasis.plugins.radio import levels
from oasis.plugins.radio import rds
from oasis.plugins.radio import sources

BLOCK_SAMPLES = 65536          # 54.6 ms of radio at 1.2 Msps
SPECTRUM_FFT = 4096
SPECTRUM_AVG = 4
SPECTRUM_FPS = 10             # what daemon.py serves; unused here, the
                              # engine paces nothing.
STALL_SECONDS = 3.0            # no block for this long = a dead source
# The spectrum and what reads it (levels, MONITOR, SCAN) at most this often, never per
# block: the scope shows 10 a second, and the Pluto's 2.4 MS/s gives 37 blocks.
# Just under 0.1 s, so an RTL-SDR's pairs of blocks keep one spectrum each (~9 a second).
ANALYSIS_S = 0.09
# After a retune, samples from the old frequency are still in flight and AUTO gain is settling:
# RDS is decoded only after RDS_SETTLE_S, and a station is the dial's after RDS_LOOKS judgements.
RDS_SETTLE_S = 1.0
RDS_LOOKS = 3

# Re-prepare passes at 3, 6 and 9 s (~18 s, a Pluto's boot after power
# returns), then stop asking. See _insist_on_config.
CONFIG_RETRY_TRIES = 3
CONFIG_RETRY_BACKOFF_S = 3.0
RESPAWN_BACKOFF = 2.0
AUDIO_QUEUE_BLOCKS = 8         # ~0.4 s; enough for jitter, not for a leak
SQUELCH_OPEN_FLOOR = -120.0    # fully open: no channel is ever quieter than this
SQL_MAX_DB = 40                # the squelch: dB over the noise, 0..40, a lamp (2 dB) a step,
SQL_STEP_DB = 2                # as SIGNAL's lamps (the maintainer, 2026-10-18)
LEVEL_EMA = 0.1                # the floor and the chain-to-spectrum offset, smoothed over ~10 blocks

# The tuner's usable span. Outside it there is nothing to tune TO, so the engine
# refuses rather than driving the dongle somewhere it cannot go.
MIN_HZ, MAX_HZ = 24_000_000, 1_766_000_000


# Lives in sources.py; re-exported because engine.build_argv is a published name.
build_argv = sources.build_argv


def valid_squelch_db(db):
    return isinstance(db, int) and not isinstance(db, bool) and 0 <= db <= SQL_MAX_DB and db % SQL_STEP_DB == 0


def read_exact(stream, nbytes):
    """Read exactly nbytes, or fewer only at genuine end-of-stream.

    A single raw pipe read returns whatever the buffer holds (64 KB).
    """
    parts, got = [], 0
    while got < nbytes:
        chunk = stream.read(nbytes - got)
        if not chunk:
            break
        parts.append(chunk)
        got += len(chunk)
    return b"".join(parts)


class Subscriber:
    """A bounded audio tap. Drops the OLDEST block and counts it.

    Bounded so a stalled browser cannot grow memory; stale live audio is
    worthless; the count lets the loss be reported.
    """

    def __init__(self, maxlen=AUDIO_QUEUE_BLOCKS):
        self._q = deque(maxlen=maxlen)
        self._ev = threading.Event()
        self.dropped = 0

    def push(self, item):
        if len(self._q) == self._q.maxlen:
            self.dropped += 1
        self._q.append(item)
        self._ev.set()

    def get(self, timeout=1.0):
        """Next block, or None on timeout. Never blocks forever: a caller that
        cannot be woken is a connection that cannot be closed."""
        if not self._q and not self._ev.wait(timeout):
            return None
        self._ev.clear()
        return self._q.popleft() if self._q else None

    def __len__(self):
        return len(self._q)


def _number(text):
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


class Engine:
    """One dongle, one channel, one process.

    `spawn` and `clock` are injectable so the whole lifecycle -- stall, respawn,
    stop -- can be tested with no dongle and no waiting.
    """

    def __init__(self, serial=None, center_hz=145_500_000, mode="NFM",
                 sample_rate=None, gain="auto", ppm=0,
                 spawn=None, clock=time.monotonic, binary="rtl_sdr",
                 source=None, deemphasis=True, auto_gain=False):
        # The default source is the dongle, built from serial/gain/ppm/binary.
        self._source = source or sources.RtlSource(
            serial=serial, gain=gain, ppm=ppm, binary=binary)
        # The source's default rate: the Pluto cannot run at 1.2 MHz.
        if sample_rate is None:
            sample_rate = self._source.default_rate
        self.serial = serial
        self.sample_rate = int(sample_rate)
        self.gain = gain
        self.ppm = ppm
        # OASIS AUTO (autogain.py) where asked and the source can change its gain live.
        self._auto_ok = bool(auto_gain) and hasattr(self._source, "set_gain_live")
        self._auto = None
        self._gain_want = None                      # the latest step for the writer thread
        self._gain_writing = False
        self._use_auto(gain)
        self.binary = binary
        self._clock = clock
        self._spawn = spawn or self._spawn_real
        self._lock = threading.RLock()
        self._proc = None
        self._threads = []
        self._running = False
        self._subs = []
        self._wide = []
        self._live = False
        self._iq_subs = []                          # the channel's IQ (satellites' LRPT recording)
        self._center_hz = int(center_hz)
        self._tuned_hz = int(center_hz)
        # deemphasis: how it starts (RADIO starts flat; the operator switches it in SOUND).
        self.chain = chain_mod.Chain(self.sample_rate, mode=mode, shift_hz=0.0, deemphasis=deemphasis)
        self._recentre(self._tuned_hz)
        self.blocks = 0
        self.restarts = 0
        self._asked = 0                             # restarts the engine asked for (_restart_source)
        self.last_block_at = None
        self.last_error = None
        self.overruns = 0                 # "lost at least" lines from rtl_sdr
        self.channel_dbfs = -120.0
        self.squelch_dbfs = SQUELCH_OPEN_FLOOR      # the threshold in the channel's dBFS, from the %
        self.squelch_db = 0
        self.input_dbfs = None                      # the block's highest sample: GAIN's readout
        self.input_clip_pct = None                  # the block's samples at the ADC's rail: GAIN's overload
        self.squelch_open = True
        self.floor_db = None                        # the window's noise, one channel wide (levels.py)
        self.over_db = None                         # the dial's channel over it
        self._offset = None                         # the chain's channel power less the spectrum's channel mean
        self.on_spectrum = None                     # MONITOR's hook: f(spectrum, center_hz, span_hz, floor_db)
        # RDS, decoded from the WFM multiplex only: a retune or another mode is another station.
        self.rds = rds.Decoder()
        self._rds_key = None
        self.rds_centred = False                    # the decoded station is the dial's (rds.centred)
        self.rds_from_hz = None                     # the loudest of the dial and its neighbours: an alarm's source
        self._rds_since = None                      # the block time of the last retune (RDS_SETTLE_S)
        self._rds_looks = 0                         # judgements in a row that the station is the dial's
        self._squelch = dsp.Squelch()
        self.spectrum = np.full(SPECTRUM_FFT, -120.0, dtype=np.float32)
        self._analysed_at = None        # the block time of the last spectrum (ANALYSIS_S)
        self.spectrum_seq = 0
        self._window = np.hanning(SPECTRUM_FFT).astype(np.float32)

    # ── window arithmetic ────────────────────────────────────────────────
    @property
    def center_hz(self):
        return self._center_hz

    @property
    def tuned_hz(self):
        return self._tuned_hz

    @property
    def window(self):
        half = self.sample_rate / 2
        return (self._center_hz - half, self._center_hz + half)

    def in_window(self, hz):
        lo, hi = self.window
        return lo <= hz <= hi

    def _recentre(self, hz, upward=None):
        """Put the front end where the channel is NOT on the local oscillator.

        Used at start-up as well as by tune(). Caller holds the lock. `upward`
        is the direction of travel: tuning up lands the channel LOW in the new
        window (and down, high), so the rest of the span is ahead. None
        (start-up) puts the channel above the LO, high in the window.
        """
        guard = self._source.dc_guard_hz(self.sample_rate)
        center = hz + guard if upward else hz - guard
        # The LO (the centre) must be in range, not the window edge. If it is
        # not, try the other side of the channel, then clamp.
        lo_hz, hi_hz = self._source.min_hz, self._source.max_hz
        if not lo_hz <= center <= hi_hz:
            other = hz - guard if center > hz else hz + guard
            center = other if lo_hz <= other <= hi_hz else min(max(center, lo_hz), hi_hz)
        self._center_hz = int(center)
        self.chain.set_shift(hz - self._center_hz)

    def tune(self, hz):
        """Tune. Returns True when the front end had to be retuned.

        In the window only the rotator moves, with no mute; outside it the
        source restarts, costing a mute and an AGC resettle.
        """
        hz = int(hz)
        lo_hz, hi_hz = self._source.min_hz, self._source.max_hz
        if not lo_hz <= hz <= hi_hz:
            raise ValueError(f"{hz} Hz is outside the tuner's {lo_hz}-{hi_hz} range")
        with self._lock:
            self._tuned_hz = hz
            if self.in_window(hz):
                self.chain.set_shift(hz - self._center_hz)
                return False
            # The channel must not land on the LO (direct conversion leaks
            # there); the source says how far to stand off. The edge we left
            # by is the direction of travel, known only here.
            self._invalidate_wideband()
            self._recentre(hz, upward=hz > self.window[1])
            if self._running:
                self._restart_source()
            return True

    def set_window(self, lo_hz):
        """Put the window's lower edge where the operator says; the upper follows by the span.

        The dial stays when the new window still holds it, else it goes to the
        edge asked. Returns True when the front end had to be retuned.
        """
        lo_hz = int(lo_hz)
        center = lo_hz + self.sample_rate // 2
        min_hz, max_hz = self._source.min_hz, self._source.max_hz
        if not min_hz <= center <= max_hz:
            raise ValueError(f"a window from {lo_hz} Hz has the radio at {center} Hz, "
                             f"outside its {min_hz}-{max_hz} range")
        with self._lock:
            if center == self._center_hz:
                return False
            self._invalidate_wideband()
            self._center_hz = center
            if not self.in_window(self._tuned_hz):
                self._tuned_hz = max(lo_hz, min_hz)
            self.chain.set_shift(self._tuned_hz - center)
            if self._running:
                self._restart_source()
            return True

    def set_mode(self, mode):
        with self._lock:
            self.chain.set_mode(mode)

    def set_deemphasis(self, on):
        """FM de-emphasis on or off. Ignored by the modes that have none."""
        with self._lock:
            self.chain.set_deemphasis(on)

    def set_squelch_db(self, db):
        """The squelch in dB over the noise, 0..SQL_MAX_DB in SQL_STEP_DB steps: 0
        fully open. Judged on the channel (RF), never the audio: an empty FM
        channel demodulates to full-scale noise."""
        if not valid_squelch_db(db):
            raise ValueError(f"squelch {db!r}: 0..{SQL_MAX_DB} dB in steps of {SQL_STEP_DB}")
        with self._lock:
            self.squelch_db = int(db)

    @property
    def squelch_over_db(self):
        return self.squelch_db

    def _threshold(self):
        """The squelch in the channel's dBFS: the floor carried to the chain's scale, plus its dB."""
        if self.squelch_db == 0 or self.floor_db is None or self._offset is None:
            return SQUELCH_OPEN_FLOOR
        return self.floor_db + self._offset + self.squelch_over_db

    def _noise(self):
        """The channel's noise as an amplitude (the floor on the chain's scale); 0 until it is known."""
        if self.floor_db is None or self._offset is None:
            return 0.0
        return float(10.0 ** ((self.floor_db + self._offset) / 20.0))

    def set_serial(self, serial):
        """Point at a different dongle, or at none, under a running engine.

        Returns True when the dongle actually changed.
        """
        serial = serial or None
        with self._lock:
            # The source decides: a Pluto is addressed by URI and always says
            # False, so a serial change never restarts it.
            if not self._source.set_serial(serial):
                return False
            self.serial = serial
            running = self._running
        if running:
            self._restart_source()
        return True

    def set_sample_rate(self, hz):
        """Change the spectrum window, restarting the source (the rate is a
        command-line argument). The chain is rebuilt keeping mode and
        de-emphasis; the shift is re-derived through tune(), since a narrower
        window may strand the old one. Returns True when the rate changed.
        """
        if int(hz) not in self._source.rates:
            raise ValueError(f"{hz} is not one of {self._source.rates}")
        hz = int(hz)
        with self._lock:
            if hz == self.sample_rate:
                return False
            mode, tuned = self.chain.mode, self._tuned_hz
            deemph = self.chain.deemphasis_on
            self._invalidate_wideband()
            self.sample_rate = hz
            self.chain = chain_mod.Chain(hz, mode=mode, shift_hz=0.0,
                                         deemphasis=deemph)
            # Re-derive where the operator was pointing, against the NEW window.
            self.tune(tuned)
            if self._running:
                self._restart_source()
        return True

    def _use_auto(self, gain):
        if self._auto_ok and str(gain) in ("", "auto"):
            lo, hi = self._source.auto_range
            self._auto = self._auto or autogain.AutoGain(lo, hi)
            self._source.auto_db = self._auto.gain
        else:
            self._auto = None
            if self._auto_ok:
                self._source.auto_db = None

    def set_gain(self, gain):
        with self._lock:
            self.gain = gain
            self._source.gain = gain            # the source writes it to the SDR at its next start
            self._use_auto(gain)
            if self._running:
                self._restart_source()

    # ── lifecycle ────────────────────────────────────────────────────────
    def argv(self):
        return self._source.argv(self._center_hz, self.sample_rate)

    def _spawn_real(self, argv):
        return subprocess.Popen(argv, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, bufsize=0)

    def subscribe(self):
        sub = Subscriber()
        with self._lock:
            self._subs.append(sub)
        return sub

    def unsubscribe(self, sub):
        with self._lock:
            if sub in self._subs:
                self._subs.remove(sub)

    def wideband_state(self):
        with self._lock:
            if not self._live or (self.stalled_for() or 0) > STALL_SECONDS:
                return None
            return self._center_hz, self.sample_rate, self._tuned_hz, self.chain.mode

    def subscribe_wideband(self, center, rate):
        """A tap belongs to one uninterrupted source, even across equal settings."""
        with self._lock:
            state = self.wideband_state()
            if not state or state[:2] != (center, rate):
                return None
            sub = Subscriber(maxlen=3)
            self._wide.append(sub)
            return sub

    def unsubscribe_wideband(self, sub):
        with self._lock:
            if sub in self._wide:
                self._wide.remove(sub)

    def wideband_active(self, sub):
        with self._lock:
            return sub in self._wide and self.wideband_state() is not None

    def _invalidate_wideband(self):
        self._wide.clear()
        self._live = False

    def subscribe_iq(self):
        """The tuned channel's IQ, (channel_rate, complex64) a block: the 240 kHz IF in WFM."""
        sub = Subscriber()
        with self._lock:
            self._iq_subs.append(sub)
        return sub

    def unsubscribe_iq(self, sub):
        with self._lock:
            if sub in self._iq_subs:
                self._iq_subs.remove(sub)

    def start(self):
        with self._lock:
            if self._running:
                return
            self._running = True
        t = threading.Thread(target=self._supervise, name="rx-supervisor",
                             daemon=True)
        self._threads.append(t)
        t.start()

    def stop(self):
        with self._lock:
            self._running = False
            self._invalidate_wideband()
            proc = self._proc
        self._end_process(proc)
        for t in self._threads:
            t.join(timeout=5)
        self._threads = []

    @staticmethod
    def _end_process(proc):
        """Close the pipes first, THEN terminate, or a producer writing into
        an undrained pipe never exits."""
        if proc is None:
            return
        for stream in (getattr(proc, "stdout", None), getattr(proc, "stderr", None)):
            try:
                if stream is not None:
                    stream.close()
            except OSError:
                pass
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except Exception:
            try:
                proc.kill()
                proc.wait(timeout=3)
            except Exception:
                pass

    def _insist_on_config(self):
        """Prepare again while the radio is refusing settings. Bounded.

        A misconfigured radio never stalls, so the watchdog cannot catch it.
        Runs before the reader is spawned, never restarting a live stream. A
        few rising waits, then spawn anyway with config_errors standing; an
        unbounded retry loops forever. Skipped when the radio is not answering
        at all: that is the respawn backoff's job.
        """
        src = self._source
        for n in range(1, CONFIG_RETRY_TRIES + 1):
            if not getattr(src, "config_errors", None):
                return                       # it took; nothing to insist on
            if getattr(src, "_radio_quiet", False):
                return                       # not answering at all -- not ours
            if not self._sleep_or_stop(CONFIG_RETRY_BACKOFF_S * n):
                return                       # the engine is stopping
            try:
                src.prepare(self._center_hz, self.sample_rate)
            except Exception as exc:         # noqa: BLE001 - never fatal
                self.last_error = f"{type(exc).__name__}: {exc}"
                return

    def _write_gain(self, db):
        """A step to the radio off the block's thread (an attribute write takes ~50 ms); the latest wins."""
        with self._lock:
            self._gain_want = db
            if self._gain_writing:
                return
            self._gain_writing = True
        threading.Thread(target=self._gain_writer, name="rx-autogain", daemon=True).start()

    def _gain_writer(self):
        while True:
            with self._lock:
                db, self._gain_want = self._gain_want, None
                if db is None:
                    self._gain_writing = False
                    return
            try:
                self._source.set_gain_live(db)
            except Exception as exc:         # noqa: BLE001 - never fatal
                self.last_error = f"{type(exc).__name__}: {exc}"

    def _restart_source(self):
        """Drop the current process; the supervisor spawns the replacement at once.

        `_asked` also tells the supervisor that a source it is starting right
        now was started for settings already left.
        """
        with self._lock:
            self._invalidate_wideband()
            self._asked += 1
            proc, self._proc = self._proc, None
        self._end_process(proc)

    # ── the loops ────────────────────────────────────────────────────────
    def _supervise(self):
        while True:
            with self._lock:
                if not self._running:
                    return
            try:
                # Inside the try: no serial, or a dongle not plugged in, is
                # refused here, and must back off, not end this thread.
                with self._lock:
                    argv, asked = self.argv(), self._asked
                    center, rate = self._center_hz, self.sample_rate
                # What the command line cannot carry: the Pluto's rate,
                # bandwidth, gain and LO, before a reader exists. No-op on RTL.
                self._source.prepare(center, rate)
                self._insist_on_config()
                proc = self._spawn(argv)
            except Exception as exc:               # a missing binary, a bad path
                self.last_error = f"{type(exc).__name__}: {exc}"
                if not self._sleep_or_stop(RESPAWN_BACKOFF):
                    return
                continue
            with self._lock:
                stale = asked != self._asked        # retuned while this one was starting
                if not stale:
                    self._proc = proc
                    self.last_block_at = self._clock()
            if stale:
                self._end_process(proc)
                continue
            err = threading.Thread(target=self._drain_stderr, args=(proc,),
                                   name="rx-stderr", daemon=True)
            err.start()
            dog = threading.Thread(target=self._watchdog, args=(proc,),
                                   name="rx-watchdog", daemon=True)
            dog.start()
            self._read_blocks(proc)
            with self._lock:
                self._invalidate_wideband()
            self._end_process(proc)
            with self._lock:
                if not self._running:
                    return
                # Still ours: it ended or stalled by itself. One the engine ended (a retune)
                # is not counted and is replaced at once: the backoff is for a source that fails.
                failed = self._proc is proc
                if failed:
                    self.restarts += 1
            if failed and not self._sleep_or_stop(RESPAWN_BACKOFF):
                return

    def _watchdog(self, proc):
        """Kill a source that has stopped delivering.

        A hung producer keeps its pipe open and the reader blocked; ending it
        unblocks the read and the supervisor respawns. Process state would say
        healthy; only the absence of data is honest.
        """
        while True:
            time.sleep(0.25)
            with self._lock:
                if not self._running or self._proc is not proc:
                    return
            stalled = self.stalled_for()
            if stalled is not None and stalled > STALL_SECONDS:
                self.last_error = (f"no data for {stalled:.1f}s "
                                   f"(> {STALL_SECONDS}s) -- restarting the source")
                self._end_process(proc)
                return

    def _sleep_or_stop(self, seconds):
        """Sleep in slices so stop() is felt promptly rather than after a nap."""
        deadline = self._clock() + seconds
        while self._clock() < deadline:
            with self._lock:
                if not self._running:
                    return False
            time.sleep(0.05)
        return True

    def _drain_stderr(self, proc):
        """Read rtl_sdr's stderr and count overruns.

        Drained, or it fills and wedges the producer; counted, because dropped
        samples are audible clicks.
        """
        stream = getattr(proc, "stderr", None)
        if stream is None:
            return
        try:
            for raw in iter(stream.readline, b""):
                line = raw.decode("utf-8", "replace").strip()
                if not line:
                    continue
                if "lost" in line.lower():
                    self.overruns += 1
                    self.last_error = line
        except Exception:
            # Broad on purpose: if this thread dies, stderr fills and wedges
            # the producer.
            pass

    def _read_blocks(self, proc):
        # Bytes per IQ pair is the radio's: 2 on the RTL, 4 on an AD9361.
        need = BLOCK_SAMPLES * self._source.bytes_per_iq
        stdout = proc.stdout
        while True:
            with self._lock:
                if not self._running or self._proc is not proc:
                    return
            buf = read_exact(stdout, need)
            if len(buf) < need:
                return                      # genuine end of stream, or killed
            now = self._clock()
            try:
                self._process(buf, now, proc)
            except Exception as exc:        # never let one bad block kill the radio
                self.last_error = f"{type(exc).__name__}: {exc}"
            self.last_block_at = now
            self.blocks += 1

    def _process(self, raw, now, proc=None):
        iq = self._source.to_complex(raw)
        flat = iq.view(np.float32) if iq.dtype == np.complex64 else np.asarray(iq).view(np.float64)
        top = max(float(flat.max()), -float(flat.min())) if flat.size else 0.0    # I or Q, whichever is higher
        self.input_dbfs = 20.0 * np.log10(top + 1e-12)
        # Clipping is samples on the rail, never a level: on auto gain the top sample sits near 0 dBFS.
        # Counted only when the top reaches the rail: nothing on it is the usual block.
        rail = getattr(self._source, "clip_level", 0.999)
        clipped = int(np.count_nonzero(flat >= rail)) + int(np.count_nonzero(flat <= -rail)) if top >= rail else 0
        self.input_clip_pct = 100.0 * clipped / flat.size if flat.size else 0.0
        auto = self._auto
        if auto is not None:
            step = auto.step(self.input_clip_pct, self.input_dbfs, now)
            if step is not None:
                self._write_gain(step)
        with self._lock:
            # A read in flight can finish after a front-end restart.
            if proc is not None and (proc is not self._proc or not self._running):
                return
            self._live = True
            for tap in self._wide:
                tap.push(iq)
            self.chain.noise = self._noise()
            audio, channel = self.chain.process(iq)
            rate = self.chain.audio_rate
            mode = self.chain.mode
            mpx = self.chain.mpx if mode == "WFM" else None
            center, span, tuned = self._center_hz, self.sample_rate, self._tuned_hz
            subs = list(self._subs)
            iq_subs, iq_rate = list(self._iq_subs), self.chain.channel_rate
        for sub in iq_subs:
            sub.push((iq_rate, channel))
        settled = self._feed_rds(mpx, mode, tuned, now)
        self.channel_dbfs = dsp.channel_power_db(channel)
        analyse = self._analysed_at is None or now - self._analysed_at >= ANALYSIS_S or now < self._analysed_at
        if analyse:
            self._analysed_at = now
            # The spectrum is state, not a stream: blocks arrive in bursts, so the
            # engine keeps the latest spectrum and daemon.py paces the frames.
            spec = dsp.spectrum(iq, self._window, navg=SPECTRUM_AVG)
            self.spectrum = spec
            self.spectrum_seq += 1
            # The dial over the noise (levels.py), and the squelch carried to the chain's dBFS:
            # the chain's channel power and the spectrum's mean across it differ by a fixed
            # scale, learned here, so dsp.Squelch and the SIGNAL card keep reading dBFS.
            bw = levels.BANDWIDTH.get(mode, levels.BANDWIDTH["NFM"])
            fl = levels.floor_db(spec, levels.bins_for(bw, span, spec.size))
            ch = levels.channel_db(spec, center, span, tuned, bw)
            self.floor_db = fl if self.floor_db is None else self.floor_db + LEVEL_EMA * (fl - self.floor_db)
            if ch is not None:
                off = self.channel_dbfs - ch
                self._offset = off if self._offset is None else self._offset + LEVEL_EMA * (off - self._offset)
            self.over_db = levels.over(ch, self.floor_db)
            if mode == "WFM" and settled:
                near = {tuned + d: levels.channel_db(spec, center, span, tuned + d, bw)
                        for d in (-rds.NEIGHBOUR_HZ, rds.NEIGHBOUR_HZ)}
                near = {hz: db for hz, db in near.items() if db is not None}
                judged = rds.centred(self.rds_centred, self.over_db, ch, max(near.values()) if near else None)
                self._rds_looks = self._rds_looks + 1 if judged else 0
                self.rds_centred = judged and (self.rds_centred or self._rds_looks >= RDS_LOOKS)
                heard = {**near, tuned: ch} if ch is not None else near
                self.rds_from_hz = max(heard, key=heard.get) if heard else tuned
        self.squelch_dbfs = self._threshold()
        # Muted, not dropped: a closed squelch still sends silence, so the
        # stream keeps its timing and a quiet channel never looks stalled.
        # dsp.Squelch fades the edges in 10 ms frames.
        # DMR is never muted: DSD-FME finds its own frames, and a fade would cut their edges.
        threshold = SQUELCH_OPEN_FLOOR if mode == "DMR" else self.squelch_dbfs
        audio = self._squelch(audio, rate, channel, threshold)
        self.squelch_open = self._squelch.open
        for sub in subs:
            sub.push((rate, audio))
        hook = self.on_spectrum
        if analyse and hook is not None:
            hook(spec, center, span, self.floor_db)

    def _feed_rds(self, mpx, mode, tuned, now):
        """Feeds the decoder once the retune has settled; True when it has."""
        key = (mode, tuned)
        if key != self._rds_key:
            self._rds_key, self._rds_since = key, now
        if now - self._rds_since < RDS_SETTLE_S or now < self._rds_since:
            self.rds.reset()                    # the old frequency's samples: never decoded as this one's
            self.rds_centred, self.rds_from_hz, self._rds_looks = False, None, 0
            return False
        if mpx is not None:
            try:
                self.rds.feed(mpx)
            except Exception as exc:            # RDS is a bonus: it never stops the radio
                self.last_error = f"rds: {type(exc).__name__}: {exc}"
                self.rds.reset()
        return True

    def _rds_view(self):
        """The dial's own station only; an alarm (PTY 31) whatever it came from, with its frequency:
        a warning heard faintly or from the next channel still concerns the area."""
        if self._rds_key != (self.chain.mode, self._tuned_hz):
            return {"state": "none", "seq": -1}     # tuned, not yet a block here: the decoder is the old station's
        view = self.rds.view()
        if view.get("state") == "decoding" and view.get("pty") == 31:
            return {**view, "from_hz": self._tuned_hz if self.rds_centred else (self.rds_from_hz or self._tuned_hz)}
        return view if self.rds_centred else {"state": "none", "seq": -1}

    # ── what the card asks ───────────────────────────────────────────────
    def stalled_for(self):
        """Seconds since the last block, or None if none has ever arrived."""
        if self.last_block_at is None:
            return None
        return self._clock() - self.last_block_at

    def status(self):
        lo, hi = self.window
        stalled = self.stalled_for()
        return {
            "running": self._running,
            "source": self._source.name,
            "serial": self.serial,
            # What the radio really runs at (the Pluto lands 1 Hz low on 2.4 MHz);
            # sample_rate stays nominal for the ladder.
            "device_rate": self._source.device_rate(self.sample_rate),
            "center_hz": self._center_hz,
            "tuned_hz": self._tuned_hz,
            # How far this radio tunes (a Pluto's own word once asked), and what it said it is.
            "range_hz": [self._source.min_hz, self._source.max_hz],
            "radio": getattr(self._source, "radio", None),
            "window_hz": [lo, hi],
            "mode": self.chain.mode,
            "audio_rate": self.chain.audio_rate,
            "sample_rate": self.sample_rate,
            # This radio's spans; the AD9361 floor is 2 083 333 S/s.
            "rates": list(self._source.rates),
            "gain": self.gain,
            # What the radio runs at: AUTO's own gain, a number as set, None for the radio's AGC.
            "gain_db": (self._auto.gain if self._auto is not None
                        else None if str(self.gain) in ("", "auto") else _number(self.gain)),
            "blocks": self.blocks,
            "restarts": self.restarts,
            "overruns": self.overruns,
            "channel_dbfs": round(float(self.channel_dbfs), 1),
            "squelch_dbfs": round(float(self.squelch_dbfs), 1),
            "squelch_db": self.squelch_db,
            "input_dbfs": None if self.input_dbfs is None else round(float(self.input_dbfs), 1),
            "input_clip_pct": None if self.input_clip_pct is None else round(float(self.input_clip_pct), 3),
            "floor_db": None if self.floor_db is None else round(float(self.floor_db), 1),
            "over_db": None if self.over_db is None else round(float(self.over_db), 1),
            "squelch_open": bool(self.squelch_open),
            "deemphasis": bool(self.chain.deemphasis_on),
            # None for modes with no pre-emphasis: the card greys the switch.
            "deemphasis_us": (None if self.chain.deemphasis is None
                              else self.chain.deemphasis.micros),
            "spectrum_seq": self.spectrum_seq,
            # What the station on the dial says by RDS (WFM only), else None.
            "rds": None if self.chain.mode != "WFM" else self._rds_view(),
            "stalled_for": None if stalled is None else round(stalled, 2),
            "stalled": bool(stalled is not None and stalled > STALL_SECONDS),
            # Never-answered is not went-quiet: stalled_for() is None before
            # the first block, so `stalled` alone reads healthy for an absent radio.
            "data_seen": self.last_block_at is not None,
            "last_error": self.last_error,
            # Settings the radio did not take: delivering, but not as asked.
            # A list; empty is healthy (None would mean "not checked").
            "config_errors": list(getattr(self._source, "config_errors", []) or []),
        }
