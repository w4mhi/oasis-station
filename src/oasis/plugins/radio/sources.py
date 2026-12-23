"""Where the IQ comes from. One object per radio; the engine holds exactly one.

Two classes, not one with flags: the RTL is told everything on its command line
(so retuning means a new process); the Pluto is told by attribute writes over
the network before its reader is spawned. Every source provides:

    name, bytes_per_iq, rates, default_rate, min_hz/max_hz, radio,
    argv(), prepare(), probe(), to_complex() (-> complex64 scaled to +/-1)
"""

import subprocess
import time

import numpy as np

from oasis.common import sdr
from oasis.plugins.radio import dsp

# ── RTL ──────────────────────────────────────────────────────────────────────

RTL_RATES = (1_200_000, 960_000)


class RtlSource:
    """An RTL-SDR dongle behind `rtl_sdr`, which is what the engine always was."""

    name = "rtl"
    bytes_per_iq = 2                  # u8 I + u8 Q
    # The R820T's usable span. Outside it there is nothing to tune TO, so the
    # engine refuses rather than driving the dongle somewhere it cannot go.
    min_hz, max_hz = 24_000_000, 1_766_000_000
    clip_level = 0.993                # bytes 0 and 255 after the LUT; 1 and 254 stay under it
    radio = None                      # nothing to ask: the tuner's span is fixed

    def __init__(self, serial=None, gain="auto", ppm=0, binary="rtl_sdr"):
        self.serial = serial
        self.gain = gain
        self.ppm = ppm
        self.binary = binary
        self.rates = RTL_RATES
        self.default_rate = RTL_RATES[0]
        self._lut = dsp.u8_lut()

    def argv(self, center_hz, sample_rate):
        return build_argv(self.serial, center_hz, sample_rate,
                          self.gain, self.ppm, self.binary)

    def prepare(self, center_hz, sample_rate):
        """Nothing. Everything this radio knows arrives on its command line."""
        return None

    def probe(self):
        """Nothing to ask: the span above is the tuner's."""
        return False

    def set_serial(self, serial):
        """Point at a different dongle. True when it actually changed."""
        serial = serial or None
        if serial == self.serial:
            return False
        self.serial = serial
        return True

    def dc_guard_hz(self, sample_rate):
        """Zero: the RTL centres on the tuned frequency."""
        return 0

    def device_rate(self, requested):
        """What the dongle will actually run at. The RTL takes what it is given."""
        return int(requested)

    def to_complex(self, raw):
        # Accepts a uint8 array as well as bytes (the engine tests pass arrays).
        buf = raw if isinstance(raw, np.ndarray) else np.frombuffer(raw, dtype=np.uint8)
        return dsp.to_complex(buf, self._lut)


def build_argv(serial, center_hz, sample_rate, gain="auto", ppm=0, binary="rtl_sdr"):
    """The rtl_sdr command line. Pure, so its traps can be tested.

    -d pins the dongle by serial, or librtlsdr opens index 0 (someone else's).
    Gain goes through oasis.common.sdr.gain_args: `-g auto` is 0 dB in rtl_sdr,
    so AGC means omitting -g.
    """
    # The serial, resolved to its index now (USB order changes when a dongle
    # moves). No serial, or one not plugged in, is refused: without -d, or with
    # the serial itself, rtl_sdr opens index 0 or reads the serial as an index.
    if not serial:
        raise RuntimeError("no rtl-sdr serial: refusing to open device 0")
    device = sdr.device_args(serial)
    if device is None:
        raise RuntimeError(sdr.missing(serial))
    argv = [binary, *device]
    argv += ["-f", str(int(center_hz)), "-s", str(int(sample_rate))]
    argv += sdr.gain_args(gain)
    if ppm:
        argv += ["-p", str(int(ppm))]
    return argv + ["-"]


# ── Pluto ────────────────────────────────────────────────────────────────────

# 2.4 Msps only: the AD9361 floor is 2 083 333 S/s, and 2.4 M divides by 10
# into the same 240 kHz IF.
PLUTO_RATES = (2_400_000,)

# Asking 2 400 000 yields 2 399 999 (divider chain off 40 MHz). The chain is
# told the nominal rate, which divides to the IF; the 0.4 ppm is inaudible.
PLUTO_RATE_ERROR_PPM = 0.4

PLUTO_DEFAULT_URI = "ip:pluto.local"

# One port's I/Q: RX1, or RX2 on a Pluto in its two-receiver mode (four stream
# channels, .46). RX2 is a second antenna on the same synthesiser (one RX_LO),
# so it is a choice of antenna, never a second tuner. Its gain is its own
# receiver's (the phy's voltage1).
PLUTO_STREAM_DEV = "cf-ad9361-lpc"
PLUTO_RX = {1: ("voltage0", "voltage1"), 2: ("voltage2", "voltage3")}
PLUTO_RX_CHANNELS = PLUTO_RX[1]
PLUTO_PHY = "ad9361-phy"

# Tries per attribute write, with a rising pause: ~1.5 s worst case, enough for
# a Pluto finishing its boot, short enough not to hold the chain for a dead one.
PLUTO_ATTR_TRIES = 3
PLUTO_ATTR_BACKOFF_S = 0.5

# Read-back with tolerance: the AD9361 quantises rates and LO. 100 ppm absorbs
# that and still catches a radio left at its 30.72 MS/s default.
PLUTO_ATTR_TOLERANCE_PPM = 100.0

# The AD9361's reference, as its xo_correction holds it: the crystal told to the
# driver, so a calibrated one corrects the LO and the rate alike. ±200 ppm on .46.
PLUTO_XO_HZ = 40_000_000


def pluto_xo(ppm):
    """xo_correction for a crystal `ppm` fast (librtlsdr's sign: > 0 is fast)."""
    return int(round(PLUTO_XO_HZ * (1 + int(ppm or 0) / 1e6)))


def _attr_matches(want, got, tolerance_ppm=PLUTO_ATTR_TOLERANCE_PPM):
    """Did the radio take the value we asked for?

    Numbers compare with a tolerance; everything else exactly.
    """
    want_s, got_s = str(want).strip(), str(got).strip()
    if want_s == got_s:
        return True

    def _num(text):
        """The leading number, ignoring a unit: hardwaregain reads back as
        "-10.000000 dB"."""
        head = text.split()[0] if text.split() else text
        return float(head)

    try:
        w, g = _num(want_s), _num(got_s)
    except (TypeError, ValueError, IndexError):
        return False                 # not numbers, and they already differ
    if w == 0:
        return g == 0
    return abs(g - w) / abs(w) * 1e6 <= tolerance_ppm


class PlutoSource:
    """A PlutoSDR over libiio, reached by URI rather than by USB serial.

    Default `ip:pluto.local` (its own mDNS). Never pin an IP: it self-assigns a
    link-local address when DHCP goes unanswered.
    """

    name = "pluto"
    bytes_per_iq = 4                  # s16 I + s16 Q, 12 bits used of each
    # Until the radio says (probe()): its firmware's `frequency_available`, 70 MHz - 6 GHz
    # with the AD9364 setting, 325 MHz - 3.8 GHz on a stock AD9363. Tuning outside it
    # fails, and the remembered station would bring it back at every start.
    min_hz, max_hz = 70_000_000, 6_000_000_000
    clip_level = 2047 / 2048          # the ADC's rail: +2047 or -2048
    auto_range = (0, 60)              # OASIS AUTO's reach (autogain.py); 70 only winds up the noise

    def __init__(self, uri=PLUTO_DEFAULT_URI, gain="auto", ppm=0, rx=1,
                 binary="iio_readdev", attr_binary="iio_attr", run=None):
        self.uri = uri or PLUTO_DEFAULT_URI
        self.gain = gain
        self.ppm = int(ppm or 0)
        self.rx = 2 if str(rx) == "2" else 1
        self.rx_phy = f"voltage{self.rx - 1}"         # the receiver whose gain is set
        self.auto_db = None                           # set: "auto" is OASIS AUTO at this gain, not the AD9361's AGC
        self.radio = None                             # probe()'s: {"fw", "model", "hw", "range_hz"}
        self.binary = binary
        self.attr_binary = attr_binary
        self.rates = PLUTO_RATES
        self.default_rate = PLUTO_RATES[0]
        # Injectable for tests: callable(argv) -> str | None (stdout, empty for
        # a write, None when the tool could not be run).
        self._run = run or self._run_real
        # Settings that would not stick, newest prepare() only; published in status.
        self.config_errors = []
        # See _attr: set when a radio has proven it is not answering.
        self._radio_quiet = False
        # The last write's exit code and stderr, for _note_attr_failure.
        # An injected runner leaves them None/"".
        self.last_rc = None
        self.last_err = ""

    # -- control ---------------------------------------------------------

    def argv(self, center_hz, sample_rate):
        """The reader. Frequency and rate are set in prepare(), not here.

        -b is the transport buffer, not the engine's block. No -s: the stream
        ends when the engine kills it.
        """
        return [self.binary, "-u", self.uri, "-b", "65536",
                PLUTO_STREAM_DEV] + list(PLUTO_RX[self.rx])

    def prepare(self, center_hz, sample_rate):
        """Write the crystal, rate, bandwidth, gain and LO before the reader is spawned.

        Order matters: the crystal first (rate and LO divide from it), rate
        before rf_bandwidth (the AD9361 clamps it to the rate), LO last, so
        the tuner settles against the filter it will use.
        """
        # This prepare()'s verdict only: clear the previous attempt's failures.
        self.config_errors = []
        self._radio_quiet = False
        if self.radio is None:
            self.probe()
        # Exact: the whole ±200 ppm range sits inside the usual 100 ppm tolerance.
        self._attr("-d", PLUTO_PHY, "xo_correction", str(pluto_xo(self.ppm)), tolerance_ppm=0.03)
        if self.rx == 2 and not self._radio_quiet and self._read("-c", "-i", PLUTO_PHY, "voltage1", "rf_port_select") is None:
            # A Pluto in its one-receiver mode has no RX2: said, never read as silence.
            self.config_errors.append({"attr": "rx2", "want": "RX2", "got": None, "rc": None,
                                       "why": "this Pluto runs one receiver: RX2 needs its two-receiver mode (2r2t)"})
        rate = int(sample_rate)
        self._attr("-c", "-i", PLUTO_PHY, "voltage0", "sampling_frequency", str(rate))
        # The analog filter passes the whole window (= the rate); alias
        # rejection at the edges is the decimation ladder's job.
        self._attr("-c", "-i", PLUTO_PHY, "voltage0", "rf_bandwidth", str(rate))
        if self.gain in (None, "", "auto") and self.auto_db is not None:
            self._attr("-c", "-i", PLUTO_PHY, self.rx_phy, "gain_control_mode", "manual")
            self._attr("-c", "-i", PLUTO_PHY, self.rx_phy, "hardwaregain", str(int(self.auto_db)))
        elif self.gain in (None, "", "auto"):
            # slow_attack: a fast AGC winds the gain up into the noise during
            # minutes of silence on a monitored channel.
            self._attr("-c", "-i", PLUTO_PHY, self.rx_phy, "gain_control_mode", "slow_attack")
        else:
            self._attr("-c", "-i", PLUTO_PHY, self.rx_phy, "gain_control_mode", "manual")
            self._attr("-c", "-i", PLUTO_PHY, self.rx_phy, "hardwaregain", str(self.gain))
        self._attr("-c", "-o", PLUTO_PHY, "altvoltage0", "frequency", str(int(center_hz)))

    def probe(self):
        """Ask the radio what it is and how far it tunes. True when the range was read.

        `frequency_available` reads "[70000000 1 6000000000]"; the context lines
        "key: value". Unread, the class's range stands.
        """
        got = self._read("-c", "-o", PLUTO_PHY, "altvoltage0", "frequency_available")
        try:
            lo, _step, hi = (int(float(v)) for v in str(got).strip("[] ").split())
        except (TypeError, ValueError):
            return False
        if not 0 < lo < hi:
            return False
        ctx = {}
        for line in (self._run([self.attr_binary, "-u", self.uri, "-C"]) or "").splitlines():
            key, sep, value = line.partition(":")
            if sep:
                ctx[key.strip()] = value.strip()
        self.min_hz, self.max_hz = lo, hi
        self.radio = {"fw": ctx.get("fw_version"), "model": ctx.get("ad9361-phy,model"),
                      "hw": ctx.get("hw_model"), "range_hz": [lo, hi]}
        return True

    def set_gain_live(self, db):
        """OASIS AUTO's step while the reader runs. True when it took."""
        self.auto_db = int(db)
        return self._attr("-c", "-i", PLUTO_PHY, self.rx_phy, "hardwaregain", str(int(db)))

    def retune(self, center_hz):
        """Move the LO while the reader runs (BENCH's sweep, hop to hop). True when it took."""
        self.config_errors = []
        return self._attr("-c", "-o", PLUTO_PHY, "altvoltage0", "frequency", str(int(center_hz)))

    def device_rate(self, requested):
        """What the radio will really run at, for display. See PLUTO_RATE_ERROR_PPM."""
        return int(requested) - 1 if int(requested) == 2_400_000 else int(requested)

    def dc_guard_hz(self, sample_rate):
        """A quarter of the sample rate: how far the channel stands off the LO.

        Direct conversion leaks the LO into DC (26 dB above the floor), so the
        channel never sits at zero. fs/4 clears even a WFM channel and stays
        well inside the anti-alias filter.
        """
        return int(sample_rate) // 4

    def set_serial(self, serial):
        """Never: a Pluto is addressed by URI, not assigned by USB serial."""
        return False

    # -- samples ---------------------------------------------------------

    def to_complex(self, raw):
        """le:S12/16>>0 -> complex64 in +/-1.

        Pluto full scale is 2048: 12 bits in a 16-bit container, unshifted.
        32768 costs 24 dB and looks like a dead antenna.
        """
        buf = raw if isinstance(raw, np.ndarray) else np.frombuffer(raw, dtype="<i2")
        if buf.dtype != np.int16:
            buf = buf.view("<i2")
        pairs = (buf.size // 2) * 2
        # One pass to float32, scaled in place, read as complex64 (I, Q interleaved).
        iq = buf[:pairs].astype(np.float32)
        iq *= np.float32(1.0 / 2048.0)
        return iq.view(np.complex64)

    # -- plumbing --------------------------------------------------------

    def _attr(self, *args, tolerance_ppm=PLUTO_ATTR_TOLERANCE_PPM):
        """Write one attribute and confirm it landed. Returns True on success.

        A misconfigured radio keeps delivering, so the watchdog cannot see it:
        read back, since iio_attr can exit 0 on a value the AD9361 clamps.
        Retried, because after power returns the Pluto answers late. Never raises.
        """
        argv = [self.attr_binary, "-u", self.uri] + list(args)
        want = args[-1]
        # Once the radio has proven quiet in this prepare(), later attributes
        # get one try: an absent Pluto costs the backoff once, not per attribute.
        tries = 1 if self._radio_quiet else PLUTO_ATTR_TRIES
        answered = False
        for attempt in range(tries):
            if attempt:
                # Short and bounded.
                time.sleep(PLUTO_ATTR_BACKOFF_S * attempt)
            self._run(argv)
            got = self._read(*args[:-1])
            if got is not None:
                # It answered, whatever it said: "did not take the value" is
                # not "is not there".
                answered = True
            if got is not None and _attr_matches(want, got, tolerance_ppm):
                return True
        if tries > 1 and not answered:
            # Never answered: absent, not stubborn. `not answered` is
            # load-bearing: a radio reading back the wrong value is not quiet,
            # and must still be re-prepared.
            self._radio_quiet = True
        self._note_attr_failure(args, want)
        return False

    def _read(self, *args):
        """The value the radio holds, or None if it could not be read.

        iio_attr prints once per matching channel; the last line is ours.
        """
        out = self._run([self.attr_binary, "-u", self.uri] + list(args))
        if not out:
            return None
        lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
        return lines[-1] if lines else None

    def _note_attr_failure(self, args, want):
        """Remember a setting that would not stick, for status to publish."""
        # Take the write's rc/stderr first: _read() overwrites them.
        rc, err = self.last_rc, self.last_err
        got = self._read(*args[:-1])
        if got is not None:
            # The radio answered after all (it came up moments late), so it is
            # not quiet; otherwise _insist_on_config() would never re-prepare it.
            self._radio_quiet = False
        self.config_errors.append({"attr": args[-2] if len(args) >= 2 else "?",
                                   "want": str(want),
                                   "got": got,
                                   "rc": rc,
                                   # Trimmed: iio_attr can be chatty.
                                   "why": (err or "")[:200]})

    def _run_real(self, argv):
        """Run iio_attr: stdout, or None if the tool could not run. Never fatal.

        One signature for reads and writes, matching the injected runner.
        """
        try:
            p = subprocess.run(argv, capture_output=True, timeout=15, text=True)
            # Kept for config_errors: the tool's complaint says why it failed.
            # Stashed, not returned, to keep the one-value contract.
            self.last_rc = p.returncode
            self.last_err = (p.stderr or "").strip()
            return p.stdout or ""
        except Exception as exc:                   # pragma: no cover - defensive
            self.last_rc, self.last_err = None, "%s: %s" % (type(exc).__name__, exc)
            return None


# ── choosing one ─────────────────────────────────────────────────────────────

def source_for(spec, serial=None, gain="auto", ppm=0, rx=1):
    """Build a source from a config string.

    "rtl" (or empty), "pluto", or "pluto:<uri>". Anything else is refused, not
    guessed: a silent fallback to the RTL looks like a broken Pluto.
    """
    text = (spec or "rtl").strip()
    if text in ("rtl", "rtl-sdr", "rtlsdr"):
        return RtlSource(serial=serial, gain=gain, ppm=ppm)
    if text == "pluto":
        return PlutoSource(gain=gain, ppm=ppm, rx=rx)
    if text.startswith("pluto:"):
        return PlutoSource(uri=text[len("pluto:"):].strip() or PLUTO_DEFAULT_URI,
                           gain=gain, ppm=ppm, rx=rx)
    raise ValueError(f"unknown receiver source {spec!r}; use 'rtl' or 'pluto[:uri]'")
