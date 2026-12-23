"""oasis-receiver: the RADIO tab's receiver daemon (the receiver plugin).

    python3 -m oasis.plugins.receiver [--source rtl|pluto[:uri]] [--serial S]
                                      [--gain auto|N] [--ppm N] [--freq F] [--mode M]

The reconciler starts this only while a device is connected to RADIO, after
receiver-configure has written the device into /etc/default/oasis-receiver;
a new connection is a stop and a start. Runs on the system Python with
python3-numpy, never the operator's venv. State lives in OASIS_DATA_DIR/receiver/.
"""
import argparse
import os
import signal
import sys
import threading
import time

from oasis.common import channels, flowfile
from oasis.plugins.receiver import flow as rxflow
from oasis.plugins.receiver import last_station

# Where a never-tuned box wakes: the country's FM calling frequency (channels.json),
# in NFM. The start mode must agree with what the start frequency is for.
DEFAULT_FREQ = "146.520M"
DEFAULT_MODE = "NFM"
MOVED_TOPIC = "receiver.start_moved"


def _freq(text):
    """Accept 162.550M, 162550000 or 145.5."""
    t = str(text).strip().upper()
    if t.endswith("M"):
        return int(round(float(t[:-1]) * 1e6))
    hz = float(t)
    return int(round(hz * 1e6)) if hz < 10_000 else int(hz)


def _say_moved(was_hz, hz, lo_hz, hi_hz):
    """SYSLOG's line for a start moved into range. Best effort: no oasis-state, no line."""
    from oasis.state import client
    pub = client.Publisher("oasis-receiver")
    if not pub.connect():
        return
    mhz = {k: f"{v / 1e6:.3f}" for k, v in (("from_mhz", was_hz), ("to_mhz", hz), ("lo_mhz", lo_hz), ("hi_mhz", hi_hz))}
    pub.send(MOVED_TOPIC, dict(mhz, syslog="receiver.syslog.start_moved"), "warning")
    pub.close()


def data_dir():
    return os.environ.get("OASIS_DATA_DIR") or os.path.join(os.getcwd(), "data")


def main(argv=None):
    env = os.environ
    ap = argparse.ArgumentParser(prog="oasis-receiver", description="OASIS receiver daemon")
    ap.add_argument("--source", default=env.get("SOURCE") or "rtl", help="rtl | pluto | pluto:<uri>")
    ap.add_argument("--serial", default=env.get("SERIAL") or None, help="the RTL-SDR's serial")
    ap.add_argument("--gain", default=env.get("GAIN") or "auto",
                    help="'auto' omits -g entirely, which is the only way to get real AGC")
    ap.add_argument("--ppm", type=int, default=int(env.get("PPM") or 0))
    ap.add_argument("--rx", type=int, choices=(1, 2), default=int(env.get("RX") or 1), help="the Pluto's receive port")
    ap.add_argument("--freq", default=None, help="start frequency (default: the last station, else the country's calling frequency)")
    ap.add_argument("--mode", default=None, help=f"start mode (default: the last station, else {DEFAULT_MODE})")
    ap.add_argument("--port", type=int, default=None)
    ap.add_argument("--check", action="store_true", help="report what the receiver would do, then exit")
    args = ap.parse_args(argv)

    root = data_dir()
    calling_hz = channels.calling_hz(env.get("COUNTRY") or "") or _freq(DEFAULT_FREQ)
    remembered_hz, _ = last_station.load(root)
    start_hz, start_mode = last_station.choose(
        None if args.freq is None else _freq(args.freq), args.mode, calling_hz, DEFAULT_MODE, root)

    try:
        import numpy                                              # noqa: F401
    except ImportError:
        print("oasis-receiver: numpy is missing (python3-numpy); reinstall the receiver plugin", file=sys.stderr)
        return 1

    from oasis.plugins.receiver import daemon as rxd
    from oasis.plugins.radio import engine as rxe
    from oasis.plugins.radio import sources as rxs

    try:
        src = rxs.source_for(args.source, serial=args.serial, gain=args.gain, ppm=args.ppm, rx=args.rx)
    except ValueError as exc:
        print(f"oasis-receiver: {exc}", file=sys.stderr)
        return 2
    on_usb = src.name == "rtl"
    # The radio's own range (a Pluto says it): a station it cannot reach would
    # come back at every start and fail there.
    src.probe()
    was_hz = start_hz
    start_hz, start_mode, moved = last_station.reachable(start_hz, start_mode, src.min_hz, src.max_hz, calling_hz)
    if moved and not args.check:
        last_station.remember(start_hz, start_mode, root)
        _say_moved(was_hz, start_hz, src.min_hz, src.max_hz)
    if args.check:
        print(f"source : {src.name}" + (f" {args.serial or '(no serial)'}" if on_usb else f" ({src.uri})"))
        print(f"start  : {start_hz / 1e6:.6g} MHz {start_mode}"
              + (f" ({was_hz / 1e6:.6g} MHz is outside the radio's range)" if moved
                 else " (the last station)" if remembered_hz is not None and args.freq is None else " (default)"))
        return 0

    # Flat at start: no filter is on until the operator chooses one (SOUND, BAND).
    eng = rxe.Engine(source=src, serial=args.serial, center_hz=start_hz, mode=start_mode,
                     gain=args.gain, ppm=args.ppm, deemphasis=False, auto_gain=True)
    srv = rxd.serve(eng, port=args.port or rxd.API_PORT, repo_root=root)
    eng.start()
    flowfile.Writer(rxflow.PATH, lambda: eng.blocks * rxe.BLOCK_SAMPLES, device=args.serial or src.name,
                    nominal=lambda: eng.sample_rate).start(threading.Event())

    stop = {"now": False}

    def _bye(*_):
        stop["now"] = True

    signal.signal(signal.SIGTERM, _bye)
    signal.signal(signal.SIGINT, _bye)
    print(f"oasis-receiver: {rxd.BIND}:{args.port or rxd.API_PORT} source={src.name}"
          + (f" sdr={args.serial or 'none'}" if on_usb else f" uri={src.uri}")
          + f" {start_hz / 1e6:.6g}M {start_mode}"
          + (f" ({was_hz / 1e6:.6g}M is outside {src.min_hz / 1e6:.6g}-{src.max_hz / 1e6:.6g}M)" if moved
             else "" if remembered_hz is None or args.freq is not None else " (the last station)"), flush=True)
    while not stop["now"]:
        time.sleep(0.25)
    eng.stop()
    srv.stopping = True
    srv.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
