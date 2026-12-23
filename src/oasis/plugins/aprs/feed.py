"""oasis-aprs-feed: the APRS channel of an SDR (APRS's FEED option),
demodulated, streamed to GrayWolf (its SDR UDP input) and measured. Run by its
unit, started by the reconciler once a radio is connected to APRS FEED.

  an RTL-SDR: rtl_fm -f <the station's APRS frequency> -M fm -s 48000 ... -
              (as old oasis proved, unchanged: decided 2026-10-05)
  the Pluto:  iio_readdev IQ -> the radio plugin's fm.Demodulated (rotator,
              decimator, FM discriminator) -> 48 kHz s16 on rtl_fm's scale
     | this: UDP datagrams to 127.0.0.1:7355, 1920 bytes each (old oasis's socat -b)
     -> /run/oasis-aprs-feed/stats.json every STATS_S: samples per second, and
        the radio opened

The relay is what makes the stream measurable without sniffing it as root
(old oasis ran tcpdump). rtl_fm hangs rather than crashes when its dongle
re-enumerates: the count goes to zero, the flow reads not flowing, the
reconciler restarts it (SILENT). When the radio's stream ends this exits.

Settings come from /etc/default/oasis-aprs-feed, which aprs-feed-configure
writes before each start: SOURCE, SERIAL, FREQ_MHZ, GAIN, PPM, FIR, VOL, PORT, RX (the Pluto's port).
FIR and VOL are the SDR's, as TUNE measured them: GrayWolf hears what direwolf heard.
"""
import json
import os
import socket
import subprocess
import sys
import time

from oasis.common import sdr

RATE = 48000
CHUNK = 1920
STATS_S = 5
RUN = "/run/oasis-aprs-feed"


def command(freq_mhz, gain, ppm, device, fir="off"):
    return ["rtl_fm", "-f", f"{float(freq_mhz):.4f}M", "-M", "fm", "-s", str(RATE),
            *([] if fir in (None, "off") else ["-F", str(fir)]),
            *sdr.gain_args(gain), "-p", str(int(ppm or 0)), *device, "-"]


class Scaled:
    """The audio times the SDR's volume (TUNE's scaling); the highest level since
    take_level() last asked, for the stats."""

    def __init__(self, stream, vol):
        self.stream, self.vol, self.level = stream, float(vol), 0

    def read(self, n):
        data = self.stream.read(n)
        if not data:
            return data
        out, level = sdr.scale_s16(data, self.vol)
        self.level = max(self.level, level)
        return out

    def take_level(self):
        level, self.level = self.level, 0
        return level


def write_stats(path, samples_per_s, serial, now, audio=None):
    tmp = f"{path}.tmp"
    with open(tmp, "w") as f:
        json.dump({"samples_per_s": round(samples_per_s), "device": serial, "at": now, "audio": audio}, f)
    os.replace(tmp, path)


def relay(stream, send, stats, clock=time.monotonic, wall=time.time):
    """Forward the stream in CHUNK datagrams; stats(samples_per_s, now) every
    STATS_S. Returns when the stream ends."""
    count, since = 0, clock()
    stats(0, wall())
    while True:
        data = stream.read(CHUNK)
        if not data:
            return
        send(data)
        count += len(data)
        now = clock()
        if now - since >= STATS_S:
            stats(count / 2 / (now - since), wall())      # 16-bit mono: two bytes a sample
            count, since = 0, now


def open_radio(env):
    """(process, a stream of 48 kHz s16 audio, the device it opened, a line
    for the log), or None when the radio is not there."""
    freq_mhz = float(env.get("FREQ_MHZ", "144.39"))
    source = env.get("SOURCE", "rtl")
    if source.startswith("pluto"):
        from oasis.plugins.radio import sources
        from oasis.plugins.radio import fm
        radio = sources.source_for(source, gain=env.get("GAIN") or "auto", ppm=int(env.get("PPM") or 0),
                                     rx=env.get("RX") or 1)
        lo, rate = fm.tuning(int(round(freq_mhz * 1e6)))
        radio.prepare(lo, rate)
        argv = radio.argv(lo, rate)
        proc = subprocess.Popen(argv, stdout=subprocess.PIPE)
        return proc, fm.Demodulated(proc.stdout, radio), None, " ".join(argv) + " | DSP"
    serial = env.get("SERIAL", "")
    device = sdr.device_args(serial)
    if device is None:
        return None
    cmd = command(freq_mhz, env.get("GAIN"), env.get("PPM", "0"), device, env.get("FIR", "off"))
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    return proc, proc.stdout, serial, " ".join(cmd)


def main():
    opened = open_radio(os.environ)
    if opened is None:
        print(f"oasis-aprs-feed: {sdr.missing(os.environ.get('SERIAL', ''))}", file=sys.stderr, flush=True)
        return 3
    proc, stream, device, line = opened
    stream = Scaled(stream, os.environ.get("VOL", "1.0"))
    port = int(os.environ.get("PORT", "7355"))
    print(f"oasis-aprs-feed: {line} × {stream.vol:g} -> 127.0.0.1:{port}", flush=True)
    os.makedirs(RUN, exist_ok=True)
    stats_path = os.path.join(RUN, "stats.json")
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        relay(stream, lambda d: sock.sendto(d, ("127.0.0.1", port)),
              lambda sps, now: write_stats(stats_path, sps, device, now, stream.take_level()))
    finally:
        proc.terminate()
    return proc.wait() or 1               # the stream ended: never a clean exit for the reconciler


if __name__ == "__main__":
    sys.exit(main())
