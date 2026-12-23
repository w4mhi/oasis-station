"""direwolf as a receive-only decoder of demodulated audio: its argv, its
config and the lines it prints, parsed. BENCH's TUNE and the satellites'
listening run it the same way: s16le mono at RATE on stdin.

The config opens no audio device and no port (AGW and KISS 0): it can only
listen, and no machine on the LAN can make it key a radio.
"""
import re
from collections import namedtuple

RATE = 48000
CONF = "ADEVICE - null\nACHANNELS 1\nCHANNEL 0\nMODEM 1200\nAGWPORT 0\nKISSPORT 0\n"

# decoders / of: how many of direwolf's decoders got the frame ("|||||_|__"), None when it runs one.
Level = namedtuple("Level", "level lo hi decoders of", defaults=(None, None))
Dcd = namedtuple("Dcd", "on")              # -d o: it locked onto a frame's flags (on) or let go
Stat = namedtuple("Stat", "rate_k errors level")
Packet = namedtuple("Packet", "src dest path payload")

_AUDIO_RE = re.compile(r"audio level = (\d+)\((\d+)/(\d+)\)(?:\s+([|_]+)(?:\s|$))?")
_DCD_RE = re.compile(r"^DCD \d+ = ([01])\s*$")
_ASTAT_RE = re.compile(r"Sample rate approx\.\s*([\d.]+)\s*k,\s*(\d+)\s*errors,"
                       r"\s*receive audio level CH\d+\s+(\d+)")
_CALL = r"[A-Z0-9]{1,6}(?:-\d{1,2})?"
_PKT_RE = re.compile(rf"^\[\d+(?:\.\d+)?\]\s+({_CALL})>({_CALL})([^:]*):(.*)$")


def argv(conf_path, rate=RATE, dcd=False):
    """dcd: print DCD on and off (-d o), so a frame that failed its checksum still shows."""
    return ["direwolf", "-t", "0", "-a", "2", *(["-d", "o"] if dcd else []),
            "-c", conf_path, "-r", str(rate), "-D", "1", "-"]


def parse(line):
    """One line direwolf printed -> Dcd, Level, Stat, Packet or None."""
    m = _DCD_RE.match(line)
    if m:
        return Dcd(m.group(1) == "1")
    m = _ASTAT_RE.search(line)
    if m:
        return Stat(float(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = _AUDIO_RE.search(line)
    if m:
        bars = m.group(4)
        return Level(int(m.group(1)), int(m.group(2)), int(m.group(3)),
                     bars.count("|") if bars else None, len(bars) if bars else None)
    m = _PKT_RE.match(line.strip())
    if m:
        return Packet(m.group(1), m.group(2), m.group(3).lstrip(","), m.group(4))
    return None
