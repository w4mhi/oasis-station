"""oasis-detect: report the station's hardware as JSON lines on stdout.

    python -m oasis.hardware --once     one snapshot, then exit
    python -m oasis.hardware            snapshot, then an event per change
    python -m oasis.hardware --publish /run/oasis/state.sock
                                        the same, also sent to oasis-state

One JSON object per line on stdout (the journal keeps them). With --publish the
same lines go to oasis-state as hardware.detect, and every (re)connection
starts with a fresh snapshot. Installed plugins add their own detection methods
and calls (hardware/plugins.py); --once is core's methods only.
"""
import argparse
import sys

from oasis.common import features, hardware
from oasis.hardware import plugins, watch
from oasis.state.client import Publisher


def main(argv=None):
    ap = argparse.ArgumentParser(prog="oasis-detect", description=__doc__.split("\n\n")[0])
    ap.add_argument("--once", action="store_true", help="print one snapshot and exit")
    ap.add_argument("--publish", metavar="SOCKET", help="also send every event to oasis-state")
    ap.add_argument("--sys", default="/sys", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    if args.once:
        watch.emit(watch.step(watch.Tracker(), args.sys), sys.stdout)
        return 0
    if not watch.available():
        print("oasis-detect: needs Linux (netlink hotplug events and /sys/bus/usb)", file=sys.stderr)
        return 2
    try:
        sources = []
        publisher = None
        if args.publish:
            publisher = Publisher("oasis-detect", args.publish, subscribe=["state.plugins"])
        loaded = plugins.Plugins(hardware.kinds(), sources, publisher)
        if publisher is not None:
            # The installed plugins arrive as state.plugins once connected.
            publisher.on_request, publisher.on_event = loaded.handle, loaded.on_event
        else:
            loaded.load(features.installed_now())
        watch.watch(sys.stdout, args.sys, publisher, sources, on_connect=loaded.republish)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
