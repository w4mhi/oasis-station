"""A recording decoded after the pass: DECODE in the bench, or the listening
daemon when a recording ends and the station decodes by itself (settings
decode_after: auto). Run as its own process on the system Python (numpy):

    python3 -m oasis.plugins.satellites.decode_file <recording.wav> [packets,sstv]

What its downlink carries (the sidecar's downlink_mode; a recording from
before it was kept: both). Packets by direwolf (radio/direwolf.py), the
pictures by sstv.py into data/user/satellites/<recording>_<n>.png. Meteor's
LRPT (a .cs8 IQ recording) by SatDump (the satellites.lrpt option), a few of
its pictures kept as <recording>_lrpt_<kind>.png and the IQ deleted when any
came; with none the IQ stays, to try again. The result in the recording's
sidecar, `decoded`; a marker beside it while it runs.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import wave

from oasis.common import paths
from oasis.plugins.radio import direwolf
from oasis.plugins.satellites import listen_api, recordings

PACKETS_KEPT = 200
MIN_LINES = 16


LRPT_PIPELINE = "meteor_m2-x_lrpt"
LRPT_TIMEOUT_S = 3 * 3600
# The pictures kept (the maintainer, 2026-10-21): the corrected colour composite, with
# and without a map, and the thermal. SatDump names its files after its composites;
# matched by words, each kind the first rule that finds one.
LRPT_KEEP = (
    ("colour", ("221",), ("map", "projected")),
    ("colour", ("natural", "color"), ("map", "projected")),
    ("colour_map", ("221", "map"), ()),
    ("colour_map", ("3a21", "projected"), ()),
    ("thermal", ("thermal",), ("projected",)),
)


def kinds_for(meta):
    if (meta.get("format") == "cs8" or str(meta.get("file", "")).endswith(".cs8")):
        return ["lrpt"] if meta.get("data", True) else []
    if meta.get("downlink_mode"):
        return listen_api.decoders(meta["downlink_mode"])
    return list(listen_api.DECODERS) if meta.get("mode") == "NFM" else []


def packets(pcm, rate, run=subprocess.run):
    """Every packet direwolf finds in s16le mono audio, in order."""
    fd, conf = tempfile.mkstemp(prefix="oasis-sat-direwolf.", suffix=".conf")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(direwolf.CONF)
        out = run(direwolf.argv(conf, rate), input=pcm, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                  timeout=600, check=False).stdout
    finally:
        os.unlink(conf)
    found = []
    for line in out.decode("utf-8", "replace").splitlines():
        ev = direwolf.parse(line)
        if isinstance(ev, direwolf.Packet):
            found.append({"src": ev.src, "dest": ev.dest, "path": ev.path, "payload": ev.payload})
    return found


def pictures(pcm, rate, folder, stem):
    """The SSTV pictures in the audio, saved; their names and modes."""
    import numpy as np                      # the system Python's; never oasis-web's
    from oasis.plugins.satellites import sstv
    audio = np.frombuffer(pcm, "<i2").astype(np.float32) / 32768.0
    out = []
    for pic in sstv.decode(audio, rate):
        if pic["lines"] < MIN_LINES:
            continue
        os.makedirs(folder, exist_ok=True)
        name = f"{stem}_{len(out) + 1}.png"
        with open(os.path.join(folder, name), "wb") as f:
            f.write(sstv.png(pic["image"]))
        out.append({"file": name, "mode": pic["mode"], "lines": pic["lines"], "complete": pic["complete"]})
    return out


def lrpt_argv(iq, out, rate, satdump="satdump"):
    return ["nice", "-n", "19", satdump, LRPT_PIPELINE, "baseband", iq, out,
            "--samplerate", str(int(rate)), "--baseband_format", "cs8"]


def _words(path):
    return set(re.split(r"[^a-z0-9]+", os.path.basename(path).lower()))


def lrpt_choose(files):
    """{kind: path} of SatDump's PNGs to keep: corrected (never a raw channel), by LRPT_KEEP."""
    pngs = sorted(f for f in files if f.lower().endswith(".png") and _words(f) & {"corrected", "projected"})
    out = {}
    for kind, want, avoid in LRPT_KEEP:
        if kind in out:
            continue
        hit = next((f for f in pngs if all(w in _words(f) for w in want) and not any(a in _words(f) for a in avoid)),
                   None)
        if hit:
            out[kind] = hit
    return out


def lrpt(full, rate, folder, stem, run=subprocess.run):
    """SatDump on one IQ recording: the pictures kept, their names; [] when none came."""
    work = tempfile.mkdtemp(prefix=f".lrpt-{stem}.", dir=os.path.dirname(full))
    try:
        try:
            run(lrpt_argv(full, work, rate), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, timeout=LRPT_TIMEOUT_S, check=False)
        except (OSError, subprocess.TimeoutExpired):
            return []
        found = [os.path.join(d, f) for d, _, fs in os.walk(work) for f in fs]
        kept = []
        for kind, src in lrpt_choose(found).items():
            os.makedirs(folder, exist_ok=True)
            name = f"{stem}_lrpt_{kind}.png"
            shutil.copyfile(src, os.path.join(folder, name))
            kept.append({"file": name, "kind": kind})
        return kept
    finally:
        shutil.rmtree(work, ignore_errors=True)


def run(name, data_dir=None, kinds=None, clock=time.time, decode_packets=packets, decode_lrpt=lrpt):
    data_dir = data_dir or paths.data_dir()
    folder = recordings.folder(data_dir)
    full = recordings.safe(folder, name)
    if not full:
        raise ValueError("unknown recording")
    mark = recordings.marker(folder, name)
    with open(mark, "w") as f:
        f.write(str(os.getpid()))
    try:
        meta = recordings.sidecar(folder, name)
        kinds = kinds or kinds_for(meta)
        done = {"at": clock(), "kinds": kinds}
        if name.endswith(".cs8"):
            done["lrpt"] = decode_lrpt(full, meta.get("rate") or listen_api.IQ_RATE, recordings.pictures(data_dir),
                                       name[:-4])
            meta = recordings.sidecar(folder, name)
            recordings.write_sidecar(folder, name, {**meta, "decoded": done})
            if done["lrpt"]:
                recordings.drop_data(folder, name)          # the pictures are what was kept (the maintainer's)
            return done
        with wave.open(full, "rb") as w:
            rate, pcm = w.getframerate(), w.readframes(w.getnframes())
        if "packets" in kinds:
            found = decode_packets(pcm, rate)
            done["packets"] = {"count": len(found), "calls": sorted({p["src"] for p in found}),
                               "list": found[:PACKETS_KEPT]}
        if "sstv" in kinds:
            done["sstv"] = pictures(pcm, rate, recordings.pictures(data_dir), name[:-4])
        meta = recordings.sidecar(folder, name)         # read again: it may have been closed meanwhile
        meta["decoded"] = done
        recordings.write_sidecar(folder, name, meta)
        return done
    finally:
        try:
            os.unlink(mark)
        except OSError:
            pass


def spawn(name, python=sys.executable, popen=subprocess.Popen):
    """Start a decode of this recording in its own process; it outlives the caller's request."""
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    env = {**os.environ, "PYTHONPATH": root, "OASIS_DATA_DIR": os.fspath(paths.data_dir())}
    return popen([python, "-m", "oasis.plugins.satellites.decode_file", name], env=env, start_new_session=True,
                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print(__doc__.strip().splitlines()[4].strip(), file=sys.stderr)
        return 2
    kinds = [k for k in argv[1].split(",") if k in listen_api.DECODERS] if len(argv) > 1 else None
    run(argv[0], kinds=kinds)
    return 0


if __name__ == "__main__":
    sys.exit(main())
