"""Recorded passes: the demodulated audio as WAV (mono, 16-bit, the mode's
rate), or Meteor's IQ as .cs8 (interleaved int8 I/Q, 240 kHz), in
data/satellites/recordings/, a .json beside each saying what it is (and, once
decoded, what came of it). An IQ deleted once decoded leaves its .json: the
row stays, with its pictures (`data: false`). The listening daemon writes them;
oasis-web lists, serves and deletes them. The pictures decoded from them are
the operator's, in data/user/satellites/ (a user-file area: backed up, on the
stick). Stdlib only.

Budget (decided 2026-09-30): 2 GB of recordings and 1 GB of the disk left
free; the oldest go first, the newest is always kept.
"""
import json
import os
import re
import shutil
import time
import wave

FOLDER = ("satellites", "recordings")
PICTURES = ("user", "satellites")
PICTURE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,140}\.png")
DECODING_STALE_S = 30 * 60
BUDGET_BYTES = 2 * 1024 ** 3
FLOOR_BYTES = 1024 ** 3
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,120}\.(wav|cs8)")
IQ_SCALE = 127.0


def folder(data_dir):
    return os.path.join(os.fspath(data_dir), *FOLDER)


def pictures(data_dir):
    return os.path.join(os.fspath(data_dir), *PICTURES)


def picture(data_dir, name):
    """The full path of a picture by its name, or None for anything else."""
    if not isinstance(name, str) or not PICTURE.fullmatch(name):
        return None
    full = os.path.join(pictures(data_dir), name)
    return full if os.path.isfile(full) else None


def marker(path, name):
    """The file that says a recording is being decoded."""
    return os.path.join(path, f".{name[:-4]}.decoding")


def decoding(path, name, now=None):
    try:
        return (now or time.time()) - os.stat(marker(path, name)).st_mtime < DECODING_STALE_S
    except OSError:
        return False


def sidecar(path, name):
    try:
        with open(os.path.join(path, name[:-4] + ".json"), encoding="utf-8") as f:
            doc = json.load(f)
        return doc if isinstance(doc, dict) else {}
    except (OSError, ValueError):
        return {}


def write_sidecar(path, name, doc):
    tmp = os.path.join(path, f".{name[:-4]}.json")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(doc, f)
    os.replace(tmp, os.path.join(path, name[:-4] + ".json"))


def file_name(sat_name, t):
    """CO-65_20261011-221500.wav: the satellite, then the UTC start."""
    safe = re.sub(r"[^A-Za-z0-9-]+", "-", sat_name or "satellite").strip("-") or "satellite"
    return f"{safe[:40]}_{time.strftime('%Y%m%d-%H%M%S', time.gmtime(t))}.wav"


def room(path, floor=FLOOR_BYTES):
    """Whether the disk holding path keeps its free floor."""
    try:
        return shutil.disk_usage(path).free >= floor
    except OSError:
        return False


def _wavs(path):
    """(mtime, name, bytes) of every recording whose data is on disk, oldest first."""
    try:
        names = [n for n in os.listdir(path) if NAME.fullmatch(n)]
    except OSError:
        return []
    out = []
    for n in names:
        try:
            st = os.stat(os.path.join(path, n))
        except OSError:
            continue
        out.append((st.st_mtime, n, st.st_size))
    return sorted(out)


def prune(path, budget=BUDGET_BYTES):
    """Delete the oldest recordings until they fit the budget; the newest stays. The names removed."""
    wavs = _wavs(path)
    total = sum(size for _, _, size in wavs)
    gone = []
    for _, n, size in wavs[:-1]:
        if total <= budget:
            break
        delete(path, n)
        total -= size
        gone.append(n)
    return gone


def safe(path, name):
    """The full path of a recording by its name, or None for anything else."""
    if not isinstance(name, str) or not NAME.fullmatch(name):
        return None
    full = os.path.join(path, name)
    return full if os.path.isfile(full) else None


def _kept_rows(path, on_disk):
    """(start, name) of the recordings whose data went and whose sidecar stays."""
    try:
        jsons = [n for n in os.listdir(path) if n.endswith(".json") and not n.startswith(".")]
    except OSError:
        return []
    out = []
    for j in jsons:
        doc = sidecar(path, j[:-5] + ".wav")          # any data name: sidecar() reads <stem>.json
        name = doc.get("file")
        if isinstance(name, str) and NAME.fullmatch(name) and name[:-4] == j[:-5] and name not in on_disk:
            out.append((doc.get("start") or 0, name))
    return out


def delete(path, name):
    """The recording and its row; a row whose data already went too."""
    if not isinstance(name, str) or not NAME.fullmatch(name):
        return False
    full, side = os.path.join(path, name), os.path.join(path, name[:-4] + ".json")
    gone = False
    for f in (full, side):
        try:
            os.remove(f)
            gone = True
        except OSError:
            pass
    return gone


def drop_data(path, name):
    """The IQ alone, once decoded: the row and its pictures stay."""
    full = safe(path, name)
    if full:
        os.remove(full)
        doc = sidecar(path, name)
        if doc:
            write_sidecar(path, name, {**doc, "data": False})


def listing(path):
    """Every recording, newest first: its sidecar's facts, its size and length."""
    disk = _wavs(path)
    rows = [(mtime, n, size, True) for mtime, n, size in disk]
    rows += [(start, n, 0, False) for start, n in _kept_rows(path, {n for _, n, _ in disk})]
    out = []
    for _, n, size, data in sorted(rows, key=lambda r: r[0], reverse=True):
        out.append({**sidecar(path, n), "file": n, "bytes": size, "data": data,
                    "iq": n.endswith(".cs8"), "decoding": decoding(path, n)})
    return out


class Writer:
    """One recording: frames as they come, the sidecar written at the start and again at the end."""

    def __init__(self, path, name, rate, meta, clock=time.time):
        os.makedirs(path, exist_ok=True)
        self.path, self.name, self.rate, self.clock = path, name, int(rate), clock
        self.meta = {**meta, "file": name, "rate": self.rate, "start": clock(), "end": None, "seconds": 0.0}
        self.frames = 0
        self._wav = wave.open(os.path.join(path, name), "wb")
        self._wav.setnchannels(1)
        self._wav.setsampwidth(2)
        self._wav.setframerate(self.rate)
        self._sidecar()

    def _sidecar(self):
        tmp = os.path.join(self.path, f".{self.name[:-4]}.json")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.meta, f)
        os.replace(tmp, os.path.join(self.path, self.name[:-4] + ".json"))

    def write(self, pcm):
        """pcm: mono s16le bytes at the writer's rate."""
        self._wav.writeframes(pcm)
        self.frames += len(pcm) // 2

    @property
    def seconds(self):
        return self.frames / self.rate

    def close(self):
        if self._wav is None:
            return
        self._wav.close()
        self._wav = None
        self.meta.update(end=self.clock(), seconds=round(self.seconds, 1))
        self._sidecar()


class IqWriter:
    """One IQ recording (.cs8): complex blocks as interleaved int8, the sidecar as Writer's."""

    def __init__(self, path, name, rate, meta, clock=time.time):
        os.makedirs(path, exist_ok=True)
        self.path, self.name, self.rate, self.clock = path, name, int(rate), clock
        self.meta = {**meta, "file": name, "rate": self.rate, "format": "cs8", "start": clock(), "end": None,
                     "seconds": 0.0}
        self.samples = 0
        self._f = open(os.path.join(path, name), "wb")
        Writer._sidecar(self)

    def write(self, iq):
        """iq: complex64 at the writer's rate."""
        import numpy as np                  # the daemon's; never oasis-web's
        pairs = np.empty(iq.size * 2, np.float32)
        pairs[0::2], pairs[1::2] = iq.real, iq.imag
        self._f.write(np.clip(np.rint(pairs * IQ_SCALE), -127, 127).astype(np.int8).tobytes())
        self.samples += iq.size

    @property
    def seconds(self):
        return self.samples / self.rate

    def close(self):
        if self._f is None:
            return
        self._f.close()
        self._f = None
        self.meta.update(end=self.clock(), seconds=round(self.seconds, 1))
        Writer._sidecar(self)
