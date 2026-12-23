"""What Hamlib says about a radio: its list (rigctl -l), a model's capabilities
(rigctl -m N -u) and serial defaults (rigctl -m N -L), in the words radio.py
uses. Hamlib's word is a claim: a read the radio refuses at run time is dropped
by radio.py, never retried. Stdlib only."""
import re
import subprocess

RIGCTL = "rigctl"
TIMEOUT_S = 10
MODES = ("FM", "AM", "USB", "LSB", "CW", "RTTY", "WFM", "DV")   # the console's (models.MODES)

# "Can get/set <what>" -> the console's word.
CAN = {"Frequency": "freq", "Mode": "mode", "PTT": "ptt", "Repeater Duplex": "duplex",
       "Repeater Offset": "offset", "CTCSS": "tone", "CTCSS Squelch": "tsql"}
# Hamlib's levels -> the console's words: settable ones, then meters (read only).
LEVELS = {"AF": "af", "RF": "rf", "SQL": "sql", "RFPOWER": "rfpower"}
METERS = {"STRENGTH": "s", "RFPOWER_METER_WATTS": "po", "SWR": "swr", "ALC": "alc"}


def _run(*args):
    try:
        out = subprocess.run([RIGCTL, *args], capture_output=True, text=True, timeout=TIMEOUT_S, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return out.stdout


def parse_list(text):
    """[{rig, mfg, model, status}] from rigctl -l; the header and blanks skipped."""
    rigs = []
    for line in text.splitlines():
        m = re.match(r"\s*(\d+)\s+(.+?)\s{2,}(.+?)\s+\d[\d.]*\s+(\S+)\s+RIG_MODEL_\w+\s*$", line)
        if m:
            rigs.append({"rig": int(m.group(1)), "mfg": m.group(2).strip(), "model": m.group(3).strip(),
                         "status": m.group(4)})
    return rigs


def _fields(text):
    out = {}
    for line in text.splitlines():
        key, sep, value = line.partition(":")
        if sep and key and not key.startswith((" ", "\t")):
            out.setdefault(key.strip(), value.strip())
    return out


def _levels(text):
    return {m.group(1) for m in re.finditer(r"([A-Z_]+)\(", text or "")}


def _conf(text):
    """{name: value} from rigctl -L: each name's "Value:" line."""
    out, name = {}, None
    for line in text.splitlines():
        m = re.match(r"(\w+): \"", line)
        if m:
            name = m.group(1)
            continue
        m = re.match(r"\s+Default: .*?, Value: (.*)$", line)
        if m and name:
            out[name] = m.group(1).strip()
            name = None
    return out


def parse_caps(dump, conf=""):
    """A model's capabilities, or None when the dump is not one."""
    f = _fields(dump)
    if "Model name" not in f:
        return None
    reads, sets = set(), set()
    for what, word in CAN.items():
        if f.get(f"Can get {what}") == "Y":
            reads.add(word)
        if f.get(f"Can set {what}") == "Y":
            sets.add(word)
    got, put = _levels(f.get("Get level")), _levels(f.get("Set level"))
    reads |= {w for k, w in LEVELS.items() if k in got} | {w for k, w in METERS.items() if k in got}
    sets |= {w for k, w in LEVELS.items() if k in put}
    sets.discard("ptt")                         # the console never keys a radio
    hamlib_modes = set((f.get("Mode list") or "").split())
    c = _conf(conf)
    speed = re.match(r"(\d+)\.\.(\d+) baud, (\d)([NEO])(\d), ctrl=(\w+)", f.get("Serial speed", ""))
    civ = int(c["civaddr"]) if c.get("civaddr", "").isdigit() and 0 < int(c["civaddr"]) < 0xE0 else 0
    return {
        "mfg": f.get("Mfg name", ""), "model": f["Model name"], "status": f.get("Backend status", ""),
        "name": f"{f.get('Mfg name', '')} {f['Model name']}".strip(),
        "bauds": [int(speed.group(1)), int(speed.group(2))] if speed else None,
        "baud": int(c["serial_speed"]) if c.get("serial_speed", "").isdigit() and int(c["serial_speed"]) else
                (int(speed.group(2)) if speed else None),
        "serial": f"{speed.group(3)}{speed.group(4)}{speed.group(5)}" if speed else "8N1",
        "handshake": "hardware" if speed and speed.group(6) == "HARDWARE" else "none",
        "civ": f"0x{civ:02X}" if civ else "",
        "modes": [m for m in MODES if m in hamlib_modes],
        "reads": sorted(reads), "sets": sorted(sets),
    }


_rigs = []


def rig_list():
    if not _rigs:
        _rigs.extend(parse_list(_run("-l")))
    return list(_rigs)


_known = {}


def caps(rig):
    """The model's capabilities from this station's Hamlib, or None (unknown model, no
    rigctl). Kept once found; a miss is asked again next time."""
    if not isinstance(rig, int) or isinstance(rig, bool) or rig <= 0:
        return None
    if rig not in _known:
        found = parse_caps(_run("-m", str(rig), "-u"), _run("-m", str(rig), "-L"))
        if found is None:
            return None
        _known[rig] = found
    return _known[rig]
