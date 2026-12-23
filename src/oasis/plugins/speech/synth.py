"""Text to speech as a cached WAV, in oasis-web: Piper with the station's
voice, run as a child (`python3 -m piper`, the text on stdin, never in argv,
no shell). The browser fetches the file and plays it; nothing here touches an
audio device.

The software is root's, put down by install.py under HOME (lib/: the piper
wheel unpacked; voices/: the model and its .onnx.json). The cache is the
operator's, data/speech/cache/.
"""
import fcntl
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import tempfile
import time
from pathlib import Path

from oasis.common import db, paths

HOME = "/opt/oasis/speech"
HOME_ENV = "OASIS_SPEECH_DIR"
SYSTEM_PYTHON = "/usr/bin/python3"
MAX_TEXT_CHARS = 300
CACHE_BUDGET_BYTES = 50 * 1024 * 1024
SYNTH_TIMEOUT_S = 120
LOCK_WAIT_S = 30
PARAMS_VERSION = "1"                  # bump to make every cached WAV again
KIND = re.compile(r"^[A-Z][A-Z0-9_]{0,31}$")
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class Refused(Exception):
    """What the voice will not or cannot say: code is the error code, status
    400 for the text, 503 for the voice (none, busy, failed)."""

    def __init__(self, code, status=400):
        super().__init__(code)
        self.code, self.status = code, status


def home():
    return Path(os.environ.get(HOME_ENV) or HOME)


def cache_dir():
    return paths.data_dir() / "speech" / "cache"


def voices():
    """The voices installed: every .onnx in voices/ with its .onnx.json beside it, by name."""
    try:
        found = sorted((home() / "voices").glob("*.onnx"))
    except OSError:
        return []
    return [m for m in found if m.with_name(m.name + ".json").is_file()]


def wanted():
    """The station's chosen voice (its `voice` setting, Setup), or None when it cannot be read."""
    try:
        if not paths.data_dir().is_dir():
            return None
        conn = db.connect()
        try:
            return db.station_settings(conn).get("voice")
        finally:
            conn.close()
    except (sqlite3.Error, OSError):
        return None


def model():
    """The voice that speaks: the station's choice when it is installed, else the first; None with none."""
    found = voices()
    want = wanted() if len(found) > 1 else None
    return next((m for m in found if m.stem == want), found[0] if found else None)


def voice_name(m=None):
    """"Jenny" from en_GB-jenny_dioco-medium.onnx; None without a voice."""
    m = m or model()
    if m is None:
        return None
    parts = m.stem.split("-")
    return (parts[1] if len(parts) > 1 else parts[0]).split("_")[0].capitalize()


def voice_lang(m=None):
    """"en" from en_GB-jenny_dioco-medium: the language the voice speaks."""
    m = m or model()
    return m.stem.split("_")[0].split("-")[0].lower() if m else "en"


def check(text):
    if not isinstance(text, str) or not text.strip():
        raise Refused("speech.empty_text")
    if len(text) > MAX_TEXT_CHARS:
        raise Refused("speech.text_too_long")
    if CONTROL.search(text):
        raise Refused("speech.invalid_text")
    return text.strip()


def label(kind):
    """The cache file's readable prefix, or "" for a kind that is not one."""
    k = str(kind or "").upper()
    return k if KIND.match(k) else ""


def cache_path(text, kind, m):
    k = label(kind)
    digest = hashlib.sha256("\0".join([PARAMS_VERSION, m.stem, k, text]).encode()).hexdigest()
    return cache_dir() / (f"{k}_{digest}.wav" if k else f"{digest}.wav")


def cached(text, kind=None):
    """The WAV if already made (its mtime touched), else None. No lock."""
    m = model()
    if m is None:
        raise Refused("speech.unavailable", 503)
    p = cache_path(check(text), kind, m)
    if p.is_file() and p.stat().st_size > 0:
        os.utime(p)
        return p
    return None


def _lock(fd, wait):
    end = time.monotonic() + wait
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            if time.monotonic() >= end:
                raise Refused("speech.busy", 503) from None
            time.sleep(0.1)


def synthesize(text, kind=None, run=None, wait=LOCK_WAIT_S):
    """The WAV for text: from the cache, or made now. One synthesis at a time
    across every process (a file lock in the cache directory)."""
    run = run or subprocess.run
    text = check(text)
    m = model()
    if m is None:
        raise Refused("speech.unavailable", 503)
    target = cache_path(text, kind, m)
    if target.is_file() and target.stat().st_size > 0:
        os.utime(target)
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    with open(target.parent / ".lock", "w") as lock:
        _lock(lock, wait)
        if target.is_file() and target.stat().st_size > 0:      # made while we waited
            return target
        fd, tmp = tempfile.mkstemp(dir=target.parent, suffix=".wav.part")
        os.close(fd)
        try:
            r = run([SYSTEM_PYTHON, "-m", "piper", "-m", str(m), "-f", tmp], input=text, text=True,
                    capture_output=True, timeout=SYNTH_TIMEOUT_S,
                    env={**os.environ, "PYTHONPATH": str(home() / "lib")})
            if r.returncode != 0 or os.path.getsize(tmp) == 0:
                raise Refused("speech.failed", 503)
            os.replace(tmp, target)
        except subprocess.TimeoutExpired:
            raise Refused("speech.failed", 503) from None
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
    prune()
    return target


def prune(budget=CACHE_BUDGET_BYTES):
    """Oldest first down to the budget; the newest is never removed."""
    try:
        files = sorted((p for p in cache_dir().glob("*.wav")), key=lambda p: p.stat().st_mtime)
    except OSError:
        return
    total = sum(p.stat().st_size for p in files)
    for p in files[:-1]:
        if total <= budget:
            break
        total -= p.stat().st_size
        p.unlink(missing_ok=True)


def status():
    """Every key, always; None where unknown."""
    m = model()
    rate = None
    if m is not None:
        try:
            rate = json.loads(m.with_name(m.name + ".json").read_text())["audio"]["sample_rate"]
        except (OSError, ValueError, KeyError, TypeError):
            rate = None
    try:
        files = list(cache_dir().glob("*.wav"))
        entries, size = len(files), sum(p.stat().st_size for p in files)
    except OSError:
        entries, size = 0, 0
    return {"available": m is not None and (home() / "lib" / "piper").is_dir(),
            "voice": voice_name(m), "model": m.stem if m else None, "sample_rate_hz": rate,
            "voices": [{"id": v.stem, "name": voice_name(v), "lang": voice_lang(v)} for v in voices()],
            "cache_entries": entries, "cache_bytes": size, "cache_budget_bytes": CACHE_BUDGET_BYTES}
