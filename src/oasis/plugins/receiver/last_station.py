"""Where the radio was last listening, so a restart comes back there.

Kept by the daemon, not the browser: the daemon restarts and chooses the start
frequency, often with no browser open. One JSON file in the data directory's
receiver/ folder. No lock, unlike memories.py: the daemon is the only writer
and replaces the file whole. If Flask ever writes here too, add one.

Never raises: a bad file or a full disk costs the memory, never the radio.
"""
import os

from oasis.common import jsonfile as atomic_json

FILENAME = "receiver-last-station.json"

# A copy of chain.MODES' keys on purpose: this runs at startup without numpy.
# tests/plugins/receiver/test_last_station.py fails if the two drift.
MODES = ("WFM", "NFM", "DMR", "AM", "USB", "LSB", "CW")

# Wider than the dongle's range because a Pluto tunes to 6 GHz. Only rejects
# nonsense (zero, negative, Hz read as MHz); the engine refuses what it cannot reach.
MIN_HZ, MAX_HZ = 24_000_000, 6_000_000_000

# No default frequency here: the caller (__main__.DEFAULT_FREQ) owns it.


# The root is always the caller's: a module-relative default turns the repo
# into a station and lets tests write a last-station file into the checkout.
def path(repo_root):
    # repo_root is the station's data directory (OASIS_DATA_DIR).
    return os.path.join(repo_root, "receiver", FILENAME)


def _clean(hz, mode):
    """The pair worth keeping, or (None, None).

    Both or neither: a frequency restored in the wrong mode looks right and
    sounds like hiss.
    """
    if isinstance(hz, bool) or not isinstance(hz, (int, float)):
        return (None, None)
    hz = int(hz)
    if not (MIN_HZ <= hz <= MAX_HZ):
        return (None, None)
    mode = str(mode or "").strip().upper()
    if mode not in MODES:
        return (None, None)
    return (hz, mode)


def load(repo_root):
    """(hz, mode) the receiver was last tuned to, or (None, None).

    (None, None) covers every way of not knowing; the caller uses the default.
    """
    try:
        data = atomic_json.read_json(path(repo_root), default={})
    except Exception:                                       # noqa: BLE001
        return (None, None)
    if not isinstance(data, dict):
        return (None, None)
    return _clean(data.get("freq_hz"), data.get("mode"))


def choose(flag_hz, flag_mode, default_hz, default_mode, repo_root):
    """Where a starting receiver should tune, as (hz, mode).

    Precedence: the flag, then the remembered station, then the default. An
    explicit --freq discards the remembered mode; --mode alone refines a
    remembered frequency.
    """
    hz, mode = load(repo_root)
    if flag_hz is None and hz is not None:
        return (hz, flag_mode or mode)
    return (default_hz if flag_hz is None else flag_hz,
            flag_mode or default_mode)


def reachable(hz, mode, lo_hz, hi_hz, calling_hz):
    """(hz, mode, moved): the start the radio can reach.

    Out of its range, the calling frequency in NFM; a radio that cannot reach
    that either (a stock Pluto has no 2 m) takes its nearest edge.
    """
    if lo_hz <= hz <= hi_hz:
        return (hz, mode, False)
    if calling_hz and lo_hz <= calling_hz <= hi_hz:
        return (calling_hz, "NFM", True)
    return (min(max(hz, lo_hz), hi_hz), "NFM", True)


def remember(hz, mode, repo_root):
    """Record where the radio is now. Returns True when something was written.

    A refused pair writes nothing rather than clearing what is stored.
    """
    hz, mode = _clean(hz, mode)
    if hz is None:
        return False
    try:
        atomic_json.write_json(path(repo_root), {"freq_hz": hz, "mode": mode})
        return True
    except Exception:                                       # noqa: BLE001
        # A full disk or a read-only root costs the memory, not the radio.
        return False
