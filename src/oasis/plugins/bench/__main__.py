"""oasis-bench: the bench's one run (SWEEP or TUNE) as a node on oasis-state.

Provides bench.start / stop / set / keepalive and publishes the retained
bench.run view. It opens a free dongle or none, and serves what TUNE's decoders
hear on :8093 (audio.py). Runs on the system Python, stdlib only until A/B
runs; an idle bench is a process doing nothing.
"""
import os
import select
import signal
import sys
import threading
import traceback

from oasis.common import sdr
from oasis.plugins.bench import audio, runner
from oasis.state import client

NAME = "oasis-bench"
TOPIC = "bench.run"
CALLS = ("bench.identify", "bench.keepalive", "bench.set", "bench.start", "bench.stop")


def answer(bench):
    """on_request for the provided calls. Publisher catches only Refused, so
    anything else raised here would end oasis-bench: it becomes a refusal."""
    def dispatch(call, args):
        if call == "bench.start":
            return bench.start(args)
        if call == "bench.stop":
            return bench.stop()
        if call == "bench.set":
            return bench.set(args)
        if call == "bench.identify":
            return bench.identify(args)
        if call == "bench.keepalive":
            return bench.keepalive()
        raise client.Refused("state.unknown_call", name=call)

    def on_request(call, args, source):
        try:
            return dispatch(call, args)
        except client.Refused:
            raise
        except (client.StateUnavailable, client.StateRefused):
            raise client.Refused("bench.bus_down") from None
        except Exception:
            traceback.print_exc(file=sys.stderr)
            raise client.Refused("bench.failed") from None
    return on_request


def _plugged():
    try:
        return sdr.enumerate_devices()
    except OSError:
        return []                       # no librtlsdr: nothing is plugged as far as the bench can tell


def serve(pub, on_connect, stop):
    """The control bus connection: reconnect, answer requests, until stop is set."""
    while not stop.is_set():
        if pub.due() and pub.connect():
            on_connect()
        if pub.connected:
            if select.select([pub.sock], [], [], 1.0)[0]:
                pub.read()
        else:
            stop.wait(max(pub.wait(), 0.2))


def main():
    pub = client.Publisher(NAME, provides=list(CALLS))
    taps = audio.Taps()
    srv = audio.serve(taps)
    bench = runner.Bench(publish=lambda v: pub.send(TOPIC, v),
                         devices=lambda: client.call("devices", {}, source=NAME),
                         plugged=_plugged,
                         run_dir=os.environ.get("RUNTIME_DIRECTORY", "/run/oasis-bench"),
                         taps=taps, audio=srv is not None,
                         record=lambda device, tuner: client.call("set_tuner", {"device": device, "tuner": tuner}, source=NAME))
    pub.on_request = answer(bench)
    stop = threading.Event()
    # The handler only sets a flag: bench.stop() takes locks the interrupted loop may hold.
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    try:
        serve(pub, lambda: pub.send(TOPIC, bench.view()), stop)
    finally:
        bench.stop()
        if srv is not None:
            srv.stopping = True
            srv.shutdown()
    return 0

if __name__ == "__main__":
    sys.exit(main())
