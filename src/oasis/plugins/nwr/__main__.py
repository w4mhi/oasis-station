"""oasis-nwr: the weather watch (the nwr plugin). One IQ capture of the NWR
band; the strongest channel (or the pinned one) demodulated into multimon-ng;
every SAME header it decodes handed to the NWR traffic source.

    rtl_sdr | iio_readdev -> capture.Watch -> multimon-ng -a EAS
      headers -> /run/oasis-nwr/same.sock, one line each (the traffic source listens)
      audio   -> :8089 /audio?hz= for whoever listens to a channel (listen.py)
      health  -> nwr.flow on oasis-state when it changes, every HEARTBEAT_S, and
                 flowing false after STALE_S without IQ (rtl_sdr hangs, never
                 exits, when its dongle re-enumerates: SILENT, then a restart)

Provides nwr.channel (the pin, at once) and nwr.test (a test header down the
same path). Exits when the radio's stream ends; the reconciler starts it again.
Settings: /etc/default/oasis-nwr (nwr-configure) and data/nwr/settings.json.
Runs on the system Python with python3-numpy.
"""
import os
import select
import signal
import socket
import subprocess
import sys
import threading
import time

from oasis.plugins.nwr import listen, same, settings
from oasis.plugins.nwr.traffic import socket_path
from oasis.state import client

NAME = "oasis-nwr"
TOPIC = "nwr.flow"
CALLS = ("nwr.channel", "nwr.test")
TEST_EVENTS = ("RWT", "RMT", "DMO")      # a station never makes a warning, only a test
BLOCK_S = 0.1
STALE_S = 5.0
HEARTBEAT_S = 30.0
MULTIMON = ["stdbuf", "-oL", "multimon-ng", "-t", "raw", "-a", "EAS", "-"]


class Headers:
    """same.sock: every connected client gets every header line."""

    def __init__(self, path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.exists(path):
            os.unlink(path)
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.bind(path)
        self.sock.listen(4)
        self.clients, self.lock = [], threading.Lock()
        threading.Thread(target=self._accept, daemon=True, name="nwr-accept").start()

    def _accept(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return                                    # the socket closed: nobody to accept
            with self.lock:
                self.clients.append(conn)

    def send(self, line):
        data = (line.strip() + "\n").encode("ascii", "replace")
        with self.lock:
            for c in list(self.clients):
                try:
                    c.sendall(data)
                except OSError:
                    self.clients.remove(c)
                    c.close()


def flow(flowing, watch, device):
    """The flow contract (flowing, device, level, reading, quality); the meter
    is the channel's margin over the rest of the band."""
    from oasis.plugins.nwr import capture
    out = {"flowing": flowing, "device": device, "channel": watch.channel, "tuned_hz": watch.channel, "margin_db": watch.margin,
           "powers": {str(h): p for h, p in watch.powers.items()}, "level": None, "lead": None, "reading": None,
           "quality": None}
    if not flowing:
        return dict(out, level=0.0 if flowing is False else None)
    if watch.margin is None:
        return out
    weak = watch.margin < capture.WEAK_DB
    return dict(out, level=round(max(0.0, min(1.0, watch.margin / capture.FULL_SCALE_DB)) * 20) / 20,
                quality="warn" if weak else None,
                lead={"key": "nwr.lead", "vars": {"db": f"{watch.margin:.0f}"}},
                reading={"key": "nwr.reading.weak" if weak else "nwr.reading", "vars": {"ch": capture.name(watch.channel)}})


class Health:
    """Publishes nwr.flow: after each measurement when what it says changed,
    every HEARTBEAT_S, and at once when the IQ stops."""

    def __init__(self, watch, device, pub, lock):
        self.watch, self.device, self.pub, self.lock = watch, device, pub, lock
        self.alive = threading.Event()
        self.last, self.sent_at, self.flowing = None, 0.0, None
        threading.Thread(target=self._watchdog, daemon=True, name="nwr-watchdog").start()

    def block(self, now):
        self.alive.set()
        if not self.flowing:
            self.flowing = True
        self.publish(now)

    def publish(self, now=None, force=False):
        now = time.monotonic() if now is None else now
        with self.lock:
            data = flow(self.flowing, self.watch, self.device)
        key = (data["flowing"], data["channel"], data["quality"], data["level"])   # level in 0.05 steps
        if force or key != self.last or now - self.sent_at >= HEARTBEAT_S:
            self.last, self.sent_at = key, now
            self.pub.send(TOPIC, data)

    def _watchdog(self):
        while True:
            if not self.alive.wait(STALE_S) and self.flowing is not False:
                self.flowing = False
                self.publish(force=True)
            self.alive.clear()


def requests(watch, headers, lock):
    """on_request for the provided calls."""
    def answer(call, args, source):
        if call == "nwr.channel":
            from oasis.plugins.nwr import capture
            hz = args.get("channel")
            if hz is not None and hz not in settings.CHANNELS:
                raise client.Refused("nwr.bad_channel")
            with lock:
                watch.set_pin(hz)
            return {"channel": watch.channel, "name": capture.name(watch.channel)}
        if call == "nwr.test":
            event = args.get("event") or "RWT"
            if event not in TEST_EVENTS:
                raise client.Refused("nwr.not_a_test", event=event)
            watch_list = settings.load()["watch"]
            line = same.header(event, ["0" + watch_list[0]] if watch_list else ["000000"], time.time())
            headers.send("EAS: " + line)
            return {"header": line}
        raise client.Refused("state.unknown_call", name=call)
    return answer


def serve(pub, on_connect):
    """The control bus connection: reconnect, answer requests."""
    while True:
        if pub.due() and pub.connect():
            on_connect()
        if pub.connected:
            if select.select([pub.sock], [], [], 1.0)[0]:
                pub.read()
        else:
            time.sleep(max(pub.wait(), 0.2))


def main():
    try:
        import numpy  # noqa: F401
    except ImportError:
        print(f"{NAME}: numpy is missing (python3-numpy); reinstall the nwr plugin", file=sys.stderr)
        return 1
    from oasis.plugins.nwr import capture
    from oasis.plugins.radio import sources

    env = os.environ
    serial = env.get("SERIAL") or None
    try:
        src = sources.source_for(env.get("SOURCE") or "rtl", serial=serial, gain=env.get("GAIN") or "auto",
                                 ppm=int(env.get("PPM") or 0), rx=env.get("RX") or 1)
    except ValueError as exc:
        print(f"{NAME}: {exc}", file=sys.stderr)
        return 2
    watch = capture.Watch(src.name, settings.load()["channel"])
    lock = threading.Lock()
    headers = Headers(socket_path())
    pub = client.Publisher(NAME, provides=list(CALLS), on_request=requests(watch, headers, lock))
    health = Health(watch, serial if src.name == "rtl" else src.name, pub, lock)
    threading.Thread(target=serve, args=(pub, lambda: health.publish(force=True)), daemon=True,
                     name="nwr-state").start()

    src.prepare(watch.lo, watch.rate)
    try:
        argv = src.argv(watch.lo, watch.rate)           # the serial, resolved to its index now
    except RuntimeError as exc:
        print(f"{NAME}: {exc}", file=sys.stderr, flush=True)
        return 3
    print(f"{NAME}: {' '.join(argv)} | multimon-ng -a EAS", flush=True)
    radio = subprocess.Popen(argv, stdout=subprocess.PIPE)
    mm = subprocess.Popen(MULTIMON, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def decode():
        for raw in mm.stdout:
            line = raw.decode("ascii", "replace").strip()
            if same.parse(line):
                print(f"{NAME}: {line}", flush=True)
                headers.send(line)
    threading.Thread(target=decode, daemon=True, name="nwr-decode").start()
    try:
        listeners = listen.Listeners()
        listen.serve(listeners)
    except OSError as exc:                 # the port taken: the watch runs on, nobody can listen
        print(f"{NAME}: no listening on :{listen.PORT}: {exc}", file=sys.stderr, flush=True)
        listeners = None

    stopping = []
    signal.signal(signal.SIGTERM, lambda *_: (stopping.append(1), radio.terminate()))
    block = int(watch.rate * BLOCK_S) * src.bytes_per_iq
    try:
        while True:
            data = radio.stdout.read(block)
            if not data:
                break
            now = time.monotonic()
            iq = src.to_complex(data)
            with lock:
                pcm = watch.process(iq, now)
                if listeners is not None:
                    listeners.feed(iq, watch.channel, pcm, watch.rate, watch.lo, watch.powers)
            if pcm:
                mm.stdin.write(pcm)
                mm.stdin.flush()
            health.block(now)
    except (BrokenPipeError, OSError) as exc:
        print(f"{NAME}: {exc!r}", file=sys.stderr, flush=True)
    finally:
        for p in (radio, mm):
            p.terminate()
    return 0 if stopping else 1           # the stream ended: never a clean exit for the reconciler


if __name__ == "__main__":
    sys.exit(main())
