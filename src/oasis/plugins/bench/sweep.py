"""SWEEP's arithmetic: the rtl_power command, its CSV, and what two sweeps differ by.

rtl_power's dBm sit on the tuner's own scale, so no number here is absolute:
every reading is a difference between two sweeps or a level above that
sweep's own floor. Pure: the runner passes data in, nothing here touches disk.
Operator-facing sentences are {"key", "vars"} pairs under bench.sweep.*,
each key written out whole (tests/test_texts.py finds uses by literal).
"""
import math
import statistics

from oasis.common import sdr

# Never "auto": a fixed, known gain is what makes two sweeps comparable.
DEFAULT_GAIN_DB = 32.8
# The R820T's own steps, thinned. rtl_power snaps any other value silently.
GAIN_CHOICES = (0.0, 8.7, 16.6, 22.9, 28.0, 32.8, 37.2, 40.2, 44.5, 49.6)
DEFAULT_PPM = 0
DWELL_CHOICES = (10, 20, 60, 120)
DEFAULT_DWELL_S = 20
MAX_DWELL_S = 120          # refuses a mistyped hour; rtl_power ends itself at -i
MAX_BINS = 4096
MIN_HZ, MAX_HZ = 1_000_000, 2_000_000_000     # rtl_power's; the Pluto brings its own
KEEP_SWEEPS = 20
MIN_CHANGE_DB = 3.0        # below this a change is the instrument, not the band
MIN_PEAK_OVER_FLOOR_DB = 3.0
DEFAULT_CHANNEL_BW_HZ = 15000    # a channel is summed, never read as one bin
CHANNEL_FLOOR_BW_MULT = 20       # a floor window must dwarf its channel
CHANNEL_FLOOR_MIN_BINS = 64      # and hold enough bins to be a quartile

# The bands the antenna sweep offers. Their marks are not here: the routes read
# configuration/core/channels.json's "user" points (and APRS at the FEED's frequency).
PRESETS = (
    {"id": "2m", "name": "2 m", "lo_hz": 144000000, "hi_hz": 148000000, "step_hz": 5000},
    {"id": "70cm", "name": "70 cm", "lo_hz": 430000000, "hi_hz": 440000000, "step_hz": 10000},
    {"id": "nwr", "name": "NWR", "lo_hz": 162375000, "hi_hz": 162575000, "step_hz": 2000},
    {"id": "adsb", "name": "ADS-B", "lo_hz": 1089000000, "hi_hz": 1091000000, "step_hz": 10000},
)


def preset(pid):
    for p in PRESETS:
        if p["id"] == pid:
            return p
    return None


def _say(name, **values):
    return {"key": name, "vars": values}


# ── the request ───────────────────────────────────────────────────────────────

def clamp_gain(gain):
    """The nearest rung the tuner has; anything unreadable is the default, never 0."""
    try:
        g = float(gain)
    except (TypeError, ValueError):
        return DEFAULT_GAIN_DB
    return min(GAIN_CHOICES, key=lambda c: abs(c - g))


def clamp_request(lo_hz, hi_hz, step_hz, dwell_s, bounds=(MIN_HZ, MAX_HZ)):
    """(True, cleaned) or (False, {"key", "vars"}). Refuses, never truncates: a
    quietly narrowed sweep is a picture of a different band."""
    try:
        lo, hi = int(lo_hz), int(hi_hz)
        step = int(step_hz)
        dwell = int(dwell_s)
    except (TypeError, ValueError, OverflowError):       # JSON 1e400 is inf
        return False, _say("bench.sweep.not_numbers")
    if lo < bounds[0] or hi > bounds[1]:
        return False, _say("bench.sweep.out_of_range")
    if hi - lo < step * 4:
        return False, _say("bench.sweep.too_narrow")
    if step < 100:
        return False, _say("bench.sweep.bin_too_fine")
    bins = (hi - lo) // step
    if bins > MAX_BINS:
        return False, _say("bench.sweep.too_many_bins", bins=bins, max=MAX_BINS)
    if dwell < 1 or dwell > MAX_DWELL_S:
        return False, _say("bench.sweep.bad_dwell", max=MAX_DWELL_S)
    return True, {"lo_hz": lo, "hi_hz": hi, "step_hz": step, "dwell_s": dwell}


def device_for(serial, device_args=sdr.device_args):
    """The rtl_* `-d` args for a serial, or ValueError with a bench error code."""
    if not serial:
        raise ValueError("bench.no_serial")
    device = device_args(serial)
    if device is None:
        raise ValueError("bench.not_answering" if sdr.on_bus(serial) else "bench.not_plugged")
    return device


def command(lo_hz, hi_hz, step_hz, dwell_s, serial, gain, ppm=0, device_args=sdr.device_args):
    """argv for one bounded rtl_power pass, CSV on stdout. -1 ends it on its own.

    The serial becomes an index through sdr.device_args (a serial is not an
    index). No serial or an unplugged one raises ValueError; never index 0.
    """
    device = device_for(serial, device_args)
    return ["rtl_power", *device, "-f", f"{int(lo_hz)}:{int(hi_hz)}:{int(step_hz)}",
            *sdr.gain_args(clamp_gain(gain)),
            "-p", str(int(ppm)), "-i", str(int(dwell_s)), "-1", "-"]


# ── reading it back ───────────────────────────────────────────────────────────

def parse_csv(text):
    """rtl_power CSV -> {"lo_hz", "step_hz", "bins"} or None.

    A wide sweep is one row per hop, in any order; keying each bin by its own
    centre stitches them and drops a duplicated hop edge.
    """
    by_hz = {}
    step = None
    for line in (text or "").splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 7:
            continue
        try:
            low = float(parts[2])
            step = float(parts[4])
            values = [float(v) for v in parts[6:] if v != ""]
        except ValueError:
            continue
        for i, dbm in enumerate(values):
            by_hz[round(low + step * i)] = dbm
    if not by_hz or not step:
        return None
    freqs = sorted(by_hz)
    return {"lo_hz": freqs[0], "step_hz": step,
            "bins": [round(by_hz[f], 2) for f in freqs]}


def floor_db(bins):
    """The quietest quarter, averaged: not the minimum, not the median."""
    if not bins:
        return None
    ordered = sorted(bins)
    take = max(1, len(ordered) // 4)
    return round(statistics.fmean(ordered[:take]), 1)


def total_db(bins):
    """All bins averaged in linear power, back in dB: how much noise there is,
    which the floor (where it bottoms out) cannot say."""
    if not bins:
        return None
    return round(10.0 * math.log10(statistics.fmean(10.0 ** (v / 10.0) for v in bins)), 1)


def spread_db(bins):
    """How uneven a trace is: its loud decile minus its quiet decile."""
    if not bins:
        return None
    ordered = sorted(bins)
    n = len(ordered)
    return round(ordered[(9 * n) // 10 if n > 1 else 0] - ordered[n // 10], 1)


def suppression_hz(sweep, top=5):
    """How far apart two reported peaks must be: a fifth of the band per
    finding, never under four bins (so adjacent NWR channels stay apart)."""
    step = (sweep or {}).get("step_hz") or 0
    width = step * max(0, len((sweep or {}).get("bins") or []) - 1)
    return max(4 * step, width / float(max(1, top) * 5))


def peaks(sweep, span_hz=None, top=5):
    """The strongest bins, each suppressing its neighbourhood, each read against
    the noise beside it (the whole-sweep floor is only the fallback)."""
    bins = (sweep or {}).get("bins") or []
    lo, step = (sweep or {}).get("lo_hz", 0), (sweep or {}).get("step_hz", 1)
    if span_hz is None:
        span_hz = suppression_hz(sweep, top)
    floor = floor_db(bins)
    out = []
    for hz, db in sorted(((lo + step * i, v) for i, v in enumerate(bins)),
                         key=lambda kv: -kv[1]):
        # Only an outer bound: below the global bar nothing clears a local one.
        if floor is not None and db - floor < MIN_PEAK_OVER_FLOOR_DB:
            break
        if any(abs(hz - p["hz"]) < span_hz for p in out):
            continue
        # Known gap: a band edge reads as a peak. A two-sided floor fixes it but
        # costs a real signal up to 3 dB; not worth it.
        local = local_floor_db(sweep, hz, step)
        if local is None:
            local = floor
        if local is not None and db - local < MIN_PEAK_OVER_FLOOR_DB:
            continue
        out.append({"hz": int(hz), "db": round(db, 1),
                    "over_floor": round(db - local, 1) if local is not None else None})
        if len(out) >= top:
            break
    return out


def _channel_bins(sweep, hz, bw_hz):
    """The bins a channel covers, or None if it falls outside the sweep."""
    bins = (sweep or {}).get("bins") or []
    lo, step = (sweep or {}).get("lo_hz", 0), (sweep or {}).get("step_hz", 0)
    if not bins or not step:
        return None
    i0 = int(round((hz - bw_hz / 2.0 - lo) / step))
    i1 = int(round((hz + bw_hz / 2.0 - lo) / step))
    i0, i1 = max(0, i0), min(len(bins) - 1, i1)
    if i0 > i1:
        return None
    return bins[i0:i1 + 1]


def channel_power(sweep, hz, bw_hz=DEFAULT_CHANNEL_BW_HZ):
    """Total power in a channel, dB on the sweep's own scale. Summed in linear
    power (two equal bins are +3 dB), over a window, never one bin."""
    seg = _channel_bins(sweep, hz, bw_hz)
    if not seg:
        return None
    return round(10 * math.log10(sum(10 ** (v / 10.0) for v in seg)), 1)


def local_floor_db(sweep, hz, bw_hz=DEFAULT_CHANNEL_BW_HZ):
    """floor_db over a window centred on the mark, clamped to the sweep: the
    noise the channel competes with, not the tuner's deaf far end or a hop seam."""
    bins = (sweep or {}).get("bins") or []
    lo, step = (sweep or {}).get("lo_hz", 0), (sweep or {}).get("step_hz", 0)
    if not bins or not step:
        return None
    width = max(CHANNEL_FLOOR_BW_MULT * bw_hz, CHANNEL_FLOOR_MIN_BINS * step)
    i0 = max(0, int(round((hz - width / 2.0 - lo) / step)))
    i1 = min(len(bins) - 1, int(round((hz + width / 2.0 - lo) / step)))
    if i0 > i1:
        return None
    return floor_db(bins[i0:i1 + 1])


def channel_snr(sweep, hz, bw_hz=DEFAULT_CHANNEL_BW_HZ):
    """How far a channel stands above this sweep's own local noise, in dB: the
    one number that compares across sweeps. (S+N)/N, noise scaled to the width."""
    seg = _channel_bins(sweep, hz, bw_hz)
    fl = local_floor_db(sweep, hz, bw_hz)
    if not seg or fl is None:
        return None
    sig = 10 * math.log10(sum(10 ** (v / 10.0) for v in seg))
    return round(sig - (fl + 10 * math.log10(len(seg))), 1)


def _hi_of(sweep):
    """The top from the bins (what was delivered), not hi_hz (what was asked)."""
    n = len((sweep or {}).get("bins") or [])
    return (sweep or {}).get("lo_hz", 0) + (sweep or {}).get("step_hz", 0) * max(0, n - 1)


def comparable(a, b):
    """(True, None) if two sweeps measured the same band the same way, else
    (False, {"key", "vars"}). The range is checked first: it is what the
    operator chose, and a bin mismatch is usually only its symptom."""
    if not a or not b:
        return False, _say("bench.sweep.two_needed")
    a_lo, a_hi = a.get("lo_hz", 0), _hi_of(a)
    b_lo, b_hi = b.get("lo_hz", 0), _hi_of(b)
    span = max(a.get("step_hz") or 1, b.get("step_hz") or 1)
    if abs(a_lo - b_lo) > span or abs(a_hi - b_hi) > span:
        return False, _say("bench.sweep.different_ranges", a_lo="%.3f" % (a_lo / 1e6),
                           a_hi="%.3f" % (a_hi / 1e6), b_lo="%.3f" % (b_lo / 1e6),
                           b_hi="%.3f" % (b_hi / 1e6))
    if a.get("step_hz") != b.get("step_hz"):
        return False, _say("bench.sweep.different_bins", a=a.get("step_hz"), b=b.get("step_hz"))
    if abs(len(a.get("bins") or []) - len(b.get("bins") or [])) > 1:
        return False, _say("bench.sweep.different_widths")
    return True, None


def _changes(delta, lo, step, span_hz, sign, a_bins=(), b_bins=(), top=5):
    """The `top` biggest changes of one sign (+1 arrivals, -1 losses), each
    suppressing its neighbourhood and carrying both levels and both local SNRs."""
    out, seen = [], []
    a_floor, b_floor = floor_db(list(a_bins)), floor_db(list(b_bins))
    a_sweep = {"lo_hz": lo, "step_hz": step, "bins": a_bins}
    b_sweep = {"lo_hz": lo, "step_hz": step, "bins": b_bins}
    for hz, d in sorted(((lo + step * i, delta[i]) for i in range(len(delta))),
                        key=lambda kv: -sign * kv[1]):
        if sign * d < MIN_CHANGE_DB:
            break
        if any(abs(hz - g) < span_hz for g in seen):
            continue
        seen.append(hz)
        i = int(round((hz - lo) / step)) if step else 0
        row = {"hz": int(hz), "delta": round(d, 1)}
        if 0 <= i < len(a_bins):
            row["a"] = round(a_bins[i], 1)
            fl = local_floor_db(a_sweep, hz, step)
            fl = a_floor if fl is None else fl
            if fl is not None:
                row["a_snr"] = round(a_bins[i] - fl, 1)
        if 0 <= i < len(b_bins):
            row["b"] = round(b_bins[i], 1)
            fl = local_floor_db(b_sweep, hz, step)
            fl = b_floor if fl is None else fl
            if fl is not None:
                row["b_snr"] = round(b_bins[i] - fl, 1)
        out.append(row)
        if len(out) >= top:
            break
    return out


# Two traces this far apart in spread, whose floor and total power moved this
# far apart, tell different stories: the floor is then reading the dips.
_UNEVEN_SPREAD_DB = 1.5
_UNEVEN_GAP_DB = 1.0


# Whole keys, spelled out: a key is searched for as a literal.
_FLOOR_KEYS = {
    ("same", None): "bench.sweep.floor_same",
    ("less", None): "bench.sweep.floor_less",
    ("more", None): "bench.sweep.floor_more",
    ("same", "lower"): "bench.sweep.floor_same_uneven_lower",
    ("same", "higher"): "bench.sweep.floor_same_uneven_higher",
    ("less", "lower"): "bench.sweep.floor_less_uneven_lower",
    ("less", "higher"): "bench.sweep.floor_less_uneven_higher",
    ("more", "lower"): "bench.sweep.floor_more_uneven_lower",
    ("more", "higher"): "bench.sweep.floor_more_uneven_higher",
}


def floor_note(delta, total_delta=None, a_spread=None, b_spread=None):
    """The sentence for the Noise floor row, as {"key", "vars"}.

    "Collects" is about total power, so total_delta wins when given. It never
    says quieter is better: a floor drops when the antenna goes deaf too.
    """
    if delta is None:
        return _say("bench.sweep.floor_what")
    said = delta if total_delta is None else total_delta
    lead = "same" if abs(said) < 1 else ("less" if said < 0 else "more")
    values = {"db": "%.1f" % abs(said)}
    uneven = None
    if (None not in (total_delta, a_spread, b_spread)
            and abs(b_spread - a_spread) >= _UNEVEN_SPREAD_DB
            and abs(delta - total_delta) >= _UNEVEN_GAP_DB):
        rough, rs, smooth, ss = (("B", b_spread, "A", a_spread) if b_spread > a_spread
                                 else ("A", a_spread, "B", b_spread))
        moved = delta if rough == "B" else -delta       # delta is B minus A
        uneven = "lower" if moved < 0 else "higher"
        values.update(rough=rough, rough_spread="%.1f" % rs, smooth=smooth,
                      smooth_spread="%.1f" % ss, moved="%.1f" % abs(moved))
    return _say(_FLOOR_KEYS[lead, uneven], **values)


def compare(a, b, marks=()):
    """What changed between two sweeps; a is the earlier, so a positive delta
    means b has more energy there. Both risers and falls are reported."""
    ok, why = comparable(a, b)
    if not ok:
        return {"ok": False, "reason": why}
    n = min(len(a["bins"]), len(b["bins"]))
    lo, step = a["lo_hz"], a["step_hz"]
    delta = [round(b["bins"][i] - a["bins"][i], 2) for i in range(n)]
    span = suppression_hz(a)
    risers = _changes(delta, lo, step, span, +1, a["bins"], b["bins"])
    falls = _changes(delta, lo, step, span, -1, a["bins"], b["bins"])
    fa, fb = floor_db(a["bins"]), floor_db(b["bins"])
    fdelta = None if (fa is None or fb is None) else round(fb - fa, 1)
    ta, tb = total_db(a["bins"]), total_db(b["bins"])
    tdelta = None if (ta is None or tb is None) else round(tb - ta, 1)
    sa, sb = spread_db(a["bins"]), spread_db(b["bins"])
    rows = [{"id": "floor", "name": _say("bench.sweep.noise_floor"), "a": fa, "b": fb,
             "a_total": ta, "b_total": tb, "a_spread": sa, "b_spread": sb,
             "note": floor_note(fdelta, tdelta, sa, sb)}]
    for m in marks or ():
        bw = m.get("bw_hz") or DEFAULT_CHANNEL_BW_HZ
        la, lb = channel_power(a, m["hz"], bw), channel_power(b, m["hz"], bw)
        if la is None or lb is None:
            continue
        rows.append({"name": m.get("name") or "%.3f MHz" % (m["hz"] / 1e6),
                     "hz": m["hz"], "a": la, "b": lb, "bw_hz": bw,
                     "a_snr": channel_snr(a, m["hz"], bw),
                     "b_snr": channel_snr(b, m["hz"], bw),
                     "note": m.get("note") or _say("bench.sweep.channel_note", khz="%g" % (bw / 1000.0))})
    for r in rows:
        if r.get("a") is not None and r.get("b") is not None:
            r["delta"] = round(r["b"] - r["a"], 1)
    out = {"ok": True, "lo_hz": lo, "step_hz": step, "delta": delta,
           "risers": risers, "falls": falls, "rows": rows}
    # A gain change moves the whole scale: warn, since each sweep against its
    # own floor still compares.
    if a.get("gain") is not None and a.get("gain") != b.get("gain"):
        out["gain_warning"] = _say("bench.sweep.gain_warning", a=a.get("gain"), b=b.get("gain"))
    return out
