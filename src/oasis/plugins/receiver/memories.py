"""The receiver's memory banks: station data, kept on the server.

The list must survive a kiosk reflash and read the same on every screen, so it
is not in localStorage (spectrum style and volume are, being per-browser).
Atomic writes do not prevent a lost update, so read-modify-write holds a lock.
The lock is per-process: Flask is the only writer. A second writing process
would need a file lock.
"""
import os
import threading

from oasis.common import jsonfile as atomic_json

FILENAME = "receiver-memories.json"

# Two banks because they are different things. `presets` is a CHIRP plan: its
# channel numbers and tones refer to the operator's real radio, and LOAD
# replaces it wholesale. `stored` is the Memory card (its file): a frequency worth
# keeping, with no plan and no meaningful channel number.
BANKS = ("presets", "stored")

# The bank a pre-split file's flat list becomes: those entries came from CHIRP.
LEGACY_KEY = "memories"
MODES = ("WFM", "NFM", "DMR", "AM", "USB", "LSB", "CW")     # last_station.MODES: a test holds them equal
# Both radios: the RTL from 24 MHz, the Pluto to 6 GHz. The radio refuses what it cannot tune.
MIN_HZ, MAX_HZ = 24_000_000, 6_000_000_000
MAX_ENTRIES = 500          # a plan, not a database; CHIRP files run to hundreds

# TONE is a transmit tone, TSQL a tone squelch, DTCS a digital code. Carried for
# the operator to set on the transmitting radio; this receiver decodes none.
TONE_KINDS = ("TONE", "TSQL", "DTCS")
MIN_TONE_HZ, MAX_TONE_HZ = 60.0, 260.0   # CTCSS runs 67.0-254.1
MAX_CH = 9999

_lock = threading.Lock()


# Longest repeater description. Mirrors chirp.js's COMMENT_MAX.
COMMENT_MAX = 80


def _clean_tone(raw):
    """A tone worth showing, or None.

    An unparseable tone becomes blank, never half-parsed. An unrecognised kind
    keeps its own name rather than being guessed as TONE.
    """
    if not isinstance(raw, dict):
        return None
    kind = str(raw.get("kind") or "").strip().upper()
    if not kind or len(kind) > 8 or not kind.isalnum():
        return None
    if kind == "DTCS":
        code = str(raw.get("code") or "").strip()
        if not code.isdigit() or len(code) > 3:
            return None
        return {"kind": "DTCS", "code": code.zfill(3)}
    try:
        hz = round(float(raw.get("hz")), 1)
    except (TypeError, ValueError):
        return None
    if not (MIN_TONE_HZ <= hz <= MAX_TONE_HZ):
        return None
    return {"kind": kind, "hz": hz}


def path(repo_root):
    # repo_root is the station's data directory (OASIS_DATA_DIR).
    return os.path.join(repo_root, "receiver", FILENAME)


def clean(entries):
    """The entries worth keeping, and how many were not.

    Validated once, here: unreachable frequencies and unknown modes drop the
    row. A bad channel number or tone drops only that field.
    """
    out, dropped = [], 0
    for item in (entries or []):
        if not isinstance(item, dict):
            dropped += 1
            continue
        try:
            hz = int(item.get("f"))
        except (TypeError, ValueError):
            dropped += 1
            continue
        mode = str(item.get("mode") or "NFM").upper()
        label = str(item.get("label") or "").strip()
        if not (MIN_HZ <= hz <= MAX_HZ) or mode not in MODES:
            dropped += 1
            continue
        # An unnamed memory is labelled with its own frequency.
        entry = {"label": label or f"{hz / 1e6:.3f}", "f": hz, "mode": mode}
        # The CHIRP channel number; absent for a Memory station.
        try:
            ch = int(item.get("ch"))
            if 0 <= ch <= MAX_CH:
                entry["ch"] = ch
        except (TypeError, ValueError):
            pass
        tone = _clean_tone(item.get("tone"))
        if tone:
            entry["tone"] = tone
        # Shift direction only, read aloud when naming a repeater ("147.080,
        # plus, tone 103.5"). The magnitude is known from the band, so not stored.
        shift = str(item.get("shift") or "").strip()
        if shift in ("+", "-"):
            entry["shift"] = shift
        # CHIRP's Comment column: what the repeater is, in words. Bounded here
        # as well as in chirp.js, since hand-edited files pass through too.
        comment = str(item.get("comment") or "").strip()
        if comment:
            entry["comment"] = comment[:COMMENT_MAX]
        out.append(entry)
        if len(out) >= MAX_ENTRIES:
            dropped += max(0, len(entries) - MAX_ENTRIES)
            break
    return out, dropped


def load_banks(repo_root):
    """Both banks, each cleaned. Missing banks come back empty, never absent.

    A legacy flat `memories` list is read as `presets`. Migrating on the read
    path survives rollback and restored backups.
    """
    data = atomic_json.read_json(path(repo_root), default={})
    if not isinstance(data, dict):
        data = {}
    banks = {}
    for name in BANKS:
        raw = data.get(name)
        if raw is None and name == "presets":
            raw = data.get(LEGACY_KEY)
        cleaned, _ = clean(raw)
        banks[name] = cleaned
    return banks


def save_bank(repo_root, bank, entries):
    """Replace ONE bank, leaving the other as it was. Returns (kept, dropped).

    Raises ValueError for an unknown bank. The read is inside the lock, or two
    tabs saving different banks would undo each other.
    """
    if bank not in BANKS:
        raise ValueError(f"unknown bank {bank!r}; known: {', '.join(BANKS)}")
    cleaned, dropped = clean(entries)
    with _lock:
        banks = load_banks(repo_root)
        banks[bank] = cleaned
        # Writing only the two known keys drops the legacy one on first save.
        atomic_json.write_json(path(repo_root), dict(banks))
    return cleaned, dropped
