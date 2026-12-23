"""TUNE's decisions: argv for rtl_fm and the decoders, line parsers, volume, plan, ranking.

Pure: the runner owns processes and pipes. No operator-facing prose here.
"""
import array
import re
import shutil
import sys

from oasis.common import sdr
from oasis.plugins.bench.sweep import device_for
from oasis.plugins.radio import direwolf
from oasis.plugins.radio.direwolf import Level, Packet, Stat  # noqa: F401  (the runner's isinstance checks)

WINDOW_S = 30          # rolling decode window while listening
STEP_S = 60            # listen window per sweep step, unless the operator picks another
STEP_CHOICES = (30, 60, 120)
STEP_MIN_PKTS = 3      # a step under this is inconclusive, never a zero
GAINS = [
    0.0, 0.9, 1.4, 2.7, 3.7, 7.7, 8.7, 12.5, 14.4, 15.7, 16.6, 19.7,
    20.7, 22.9, 25.4, 28.0, 29.7, 32.8, 33.8, 36.4, 37.2, 38.6, 40.2,
    42.1, 43.4, 43.9, 44.5, 48.0, 49.6,
]
# The Pluto's AD9361: whole dB, 0..73 (read on .46); every 5 is enough to rank.
PLUTO_GAINS = list(range(0, 71, 5))
PPMS = list(range(-50, 51, 5))
FIRS = [None, 0, 9]    # rtl_fm: no -F averages; 0-8 are one CIC; 9 adds droop compensation
FIR_CHOICES = [None, *range(10)]
# VOL scales the audio into direwolf: on .46 0.5 decoded more than 0.7 (direwolf's level 69-87 at 0.8).
VOLS = [0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0]
VOL_CHOICES = [round(0.1 * i, 1) for i in range(1, 16)]
DW_TARGET = 50         # direwolf's own level it reads best at
DIREWOLF_RATE = direwolf.RATE
MULTIMON_RATE = 22050
CONF = direwolf.CONF
_MM_RE = re.compile(r"^AFSK1200: fm (\S+) to (\S+)(?: via (\S+))?")


def gains_for(kind):
    return PLUTO_GAINS if kind == "pluto" else GAINS


def snap_gain(value, kind="rtl-sdr"):
    """The nearest rung the tuner has; librtlsdr would snap silently and the card would lie."""
    v = float(value)
    return min(gains_for(kind), key=lambda g: (abs(g - v), g))


def clamp(name, value, kind="rtl-sdr"):
    """A number in a known range, or ValueError(name). The result is used, never the request."""
    try:
        if name == "gain":
            if str(value).strip().lower() == "auto":     # the tuner's own AGC: rtl_fm gets no -g (sdr.gain_args)
                return "auto"
            v = float(value)
            top = 73.0 if kind == "pluto" else 50.0
            ok, out = 0.0 <= v <= top, snap_gain(v, kind) if 0.0 <= v <= top else None
        elif name == "ppm":
            v = int(value)
            ok, out = -200 <= v <= 200, v
        elif name == "vol":
            v = float(value)
            ok, out = 0.01 <= v <= 8.0, round(v, 2)
        elif name == "fir":
            if value is None or kind == "pluto":    # off: rtl_fm gets no -F at all; the Pluto has none
                return None
            v = int(value)
            ok, out = 0 <= v <= 9, v
        elif name == "freq_hz":
            v = int(value)
            lo, hi = (70_000_000, 6_000_000_000) if kind == "pluto" else (24_000_000, 1_766_000_000)
            ok, out = lo <= v <= hi, v
        else:
            raise ValueError(name)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(name) from None
    if not ok:
        raise ValueError(name)
    return out


def plan(gains=None, ppms=None, firs=None, vols=None):
    """[(stage, value)]: gains, then ppms, then firs, then vols (None = the whole default grid).

    An empty stage is skipped: it keeps the base value. Whole up front so "step 34 of 61" is true.
    """
    gains, ppms, firs, vols = (GAINS if gains is None else gains, PPMS if ppms is None else ppms,
                               FIRS if firs is None else firs, VOLS if vols is None else vols)
    return ([("gain", g) for g in gains] + [("ppm", p) for p in ppms] + [("fir", f) for f in firs]
            + [("vol", v) for v in vols])


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _chosen(name, values, grid, ok):
    """values as a subset of grid, in grid order, duplicates gone; ValueError(name) otherwise."""
    if not isinstance(values, list) or not all(ok(v) and v in grid for v in values):
        raise ValueError(name)
    return [g for g in grid if g in values]


def selection(args, kind="rtl-sdr"):
    """{"gains", "ppms", "firs", "vols", "step_s"} from a start request, or ValueError(the bad name).

    All absent is the default plan; of gains, ppms, firs and step_s some but not all is refused,
    naming the first missing one. vols absent beside them is a page from before VOL: no VOL stage.
    An empty list skips its stage. One value at least, overall. The Pluto ranks its own gains and
    has no FIR or VOL stage (APPLY stores neither on it).
    """
    names = ("gains", "ppms", "firs", "step_s")
    picked = any(n in args for n in names)
    if picked:
        for n in names:
            if n not in args:
                raise ValueError(n)
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
    grid = gains_for(kind)
    out = {
        "gains": _chosen("gains", args.get("gains", grid), grid, num),
        "ppms": _chosen("ppms", args.get("ppms", PPMS), PPMS, _is_int),
        "firs": [] if kind == "pluto" else _chosen("firs", args.get("firs", FIRS), FIR_CHOICES,
                                                    lambda v: v is None or _is_int(v)),
        "vols": [] if kind == "pluto" else _chosen("vols", args.get("vols", [] if picked else VOLS), VOL_CHOICES, num),
    }
    step = args.get("step_s", STEP_S)
    if not _is_int(step) or step not in STEP_CHOICES:
        raise ValueError("step_s")
    if not (out["gains"] or out["ppms"] or out["firs"] or out["vols"]):
        raise ValueError("plan")
    return dict(out, step_s=step)


def seconds_left(plan_len, index, elapsed_in_step, step_s=STEP_S):
    """Worst case: every remaining step runs its full window, so it can only finish early."""
    if index >= plan_len:
        return 0.0
    return max(0.0, (plan_len - index - 1) * step_s + max(0.0, step_s - elapsed_in_step))


def rank_stage(rows, target=50, min_decodes=1):
    """The value of the (value, decodes, level) row with most decodes, level nearest target on a tie.

    None when no row clears min_decodes: a pick from noise looks like a pick from signal.
    """
    scored = [r for r in rows if r[1] >= min_decodes]
    if not scored:
        return None
    return max(scored, key=lambda r: (r[1], -abs(r[2] - target)))[0]


def rank(results):
    """{"gain", "ppm"} (each maybe None) from [(stage, value, decodes, level[, direwolf's level])], or None.

    "fir" is present only when a FIR step scored: its None is then "off won", never "unknown".
    "vol" likewise; a tie in VOL goes to direwolf's level nearest DW_TARGET (VOL moves ours too).
    """
    rows = {"gain": [], "ppm": [], "fir": [], "vol": []}
    for row in results or []:
        stage, value, decodes, level = row[:4]
        if stage == "vol":
            dw = row[4] if len(row) > 4 and row[4] is not None else -1000
            rows["vol"].append((value, decodes, dw))
        elif stage in rows:
            rows[stage].append((value, decodes, level))
    best = {s: rank_stage(rows[s], min_decodes=STEP_MIN_PKTS) for s in ("gain", "ppm")}
    if any(r[1] >= STEP_MIN_PKTS for r in rows["fir"]):
        best["fir"] = rank_stage(rows["fir"], min_decodes=STEP_MIN_PKTS)
    if any(r[1] >= STEP_MIN_PKTS for r in rows["vol"]):
        best["vol"] = rank_stage(rows["vol"], target=DW_TARGET, min_decodes=STEP_MIN_PKTS)
    nothing = best["gain"] is None and best["ppm"] is None and "fir" not in best and "vol" not in best
    return None if nothing else best


def ranked(best, stage):
    """True when rank() picked a value for stage: gain/ppm/vol by a non-None value, fir by its key (None is off)."""
    if not best:
        return False
    return stage in best if stage == "fir" else best.get(stage) is not None


def summary(results):
    rows = list(results or [])
    scored = sum(1 for r in rows if r[2] >= STEP_MIN_PKTS)
    return {"scored": scored, "inconclusive": len(rows) - scored, "total": len(rows)}


def level_band(level):
    return "low" if level < 20 else "high" if level > 80 else "good"


def radio_argv(serial, freq_hz, rate, gain, ppm, fir, device_args=sdr.device_args):
    """argv for rtl_fm, raw PCM on stdout. The -d index comes from the serial, never index 0. fir None: no -F."""
    device = device_for(serial, device_args)
    filt = [] if fir is None else ["-F", str(fir)]
    return ["rtl_fm", *device, "-M", "fm", "-f", str(freq_hz), "-s", str(rate),
            *filt, *sdr.gain_args(gain), "-p", str(ppm), "-"]


def decoder(which=shutil.which):
    """direwolf if installed, else multimon-ng, else None."""
    if which("direwolf"):
        return "direwolf"
    return "multimon" if which("multimon-ng") else None


def decoder_argv(kind, conf_path):
    if kind == "direwolf":
        return direwolf.argv(conf_path, dcd=True)          # DCD: the frames it failed show too (attempts.py)
    return ["multimon-ng", "-t", "raw", "-a", "AFSK1200", "-"]


def rate_for(kind):
    return DIREWOLF_RATE if kind == "direwolf" else MULTIMON_RATE


def parse(kind, line):
    """One decoder line -> Level, Stat, Packet or None. multimon-ng reports packets only."""
    if kind == "multimon":
        m = _MM_RE.match(line)
        return Packet(m.group(1), m.group(2), m.group(3) or "", "") if m else None
    return direwolf.parse(line)


def scale(pcm, vol):
    """(scaled int16 LE bytes, our level 0-100): common/sdr.scale_s16, FEED's too."""
    return sdr.scale_s16(pcm, vol)
