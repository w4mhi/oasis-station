"""oasis-aprs-kiss: a Bluetooth KISS radio into GrayWolf (APRS's RADIO option).
Run by its unit as the operator, started by the reconciler once a radio is
connected to APRS RADIO in STATION.

  the radio's Serial Port (RFCOMM, dialled by common/rfcomm: no rfcomm bind, no root)
     | this: KISS bytes both ways, on 127.0.0.1:PORT (loopback only)
     -> GrayWolf, which dials it: its own KISS interface and channel (tnc.py)

GrayWolf is told once the radio answered, and again every RETRY_S until it took
it; each change of that is said in SYSLOG (aprs.kiss). Ends when the radio's
link drops (off, out of range): the reconciler starts it again. Stopped by
the station (STOP, disconnected): its interface in GrayWolf is switched off.
The radio must be in KISS mode.

Settings come from /etc/default/oasis-aprs-kiss, which aprs-kiss-configure
writes before each start: MAC, PORT.
"""
import os
import select
import signal
import socket
import sys
import threading

from oasis.common.rfcomm import ask_channel, connect
from oasis.plugins.aprs import tnc

RETRY_S = 20
TOPIC = "aprs.kiss"
SYSLOG = {"ok": ("aprs.syslog.kiss_ok", "info"), "unconfigured": ("aprs.syslog.kiss_unconfigured", "warning"),
          "unreachable": ("aprs.syslog.kiss_unreachable", "warning"), "rejected": ("aprs.syslog.kiss_rejected", "warning"),
          "refused": ("aprs.syslog.kiss_refused", "warning")}


def listener(port):
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", port))               # never 0.0.0.0: whoever reaches it keys the radio
    srv.listen(1)
    return srv


def pump(radio, srv, wake):
    """Bytes both ways until the radio's side closes ("radio") or wake is
    readable ("stopped"). One client at a time, the latest: GrayWolf redials."""
    client = None
    try:
        while True:
            ready, _, _ = select.select([s for s in (radio, srv, wake, client) if s is not None], [], [])
            if wake in ready:
                return "stopped"
            if srv in ready:
                if client is not None:
                    client.close()
                client, _ = srv.accept()
            if radio in ready:
                data = radio.recv(4096)
                if not data:
                    return "radio"
                if client is not None:
                    try:
                        client.sendall(data)
                    except OSError:
                        client.close()
                        client = None
            if client is not None and client in ready:
                try:
                    data = client.recv(4096)
                except OSError:
                    data = b""
                if data:
                    radio.sendall(data)
                else:
                    client.close()
                    client = None
    finally:
        if client is not None:
            client.close()


def tell(port, stop, publish, state=tnc.state, retry_s=RETRY_S):
    """GrayWolf told of the link, tried again until it took it; SYSLOG on each change."""
    last = None
    while not stop.is_set():
        word, channel = state(port)
        if word != last:
            last = word
            key, level = SYSLOG[word]
            publish(TOPIC, {"value": word, "channel": channel, "syslog": key}, level)
        if word == "ok":
            return
        stop.wait(retry_s)


def _publish(topic, data, level):
    from oasis.state import client
    client.publish(topic, data, source="oasis-aprs-kiss", level=level)


def main(env=os.environ, publish=_publish):
    mac, port = env.get("MAC", ""), int(env.get("PORT", "0") or 0)
    if not mac or not port:
        print("oasis-aprs-kiss: no radio configured (MAC, PORT)", file=sys.stderr)
        return 1
    ch = ask_channel(mac)
    if ch is None:
        print(f"oasis-aprs-kiss: {mac} offers no Serial Port (off, out of range or not paired)", file=sys.stderr)
        return 1
    try:
        radio = connect(mac, ch)
    except OSError as exc:
        print(f"oasis-aprs-kiss: {mac} channel {ch}: {exc}", file=sys.stderr)
        return 1
    srv = listener(port)
    wake_r, wake_w = socket.socketpair()
    stop = threading.Event()

    def on_term(*_):
        stop.set()
        wake_w.send(b"x")

    signal.signal(signal.SIGTERM, on_term)
    signal.signal(signal.SIGINT, on_term)
    print(f"oasis-aprs-kiss: {mac} channel {ch} on 127.0.0.1:{port}", flush=True)
    threading.Thread(target=tell, args=(port, stop, publish), daemon=True, name="aprs-kiss-tell").start()
    try:
        why = pump(radio, srv, wake_r)
    except OSError as exc:
        print(f"oasis-aprs-kiss: link lost: {exc}", file=sys.stderr)
        return 1
    if why == "radio":
        print("oasis-aprs-kiss: the radio closed the link", file=sys.stderr)
        return 1
    c = tnc.client()                            # stopped by the station: GrayWolf stops dialling
    if c is not None:
        tnc.disable(c)
    return 0


if __name__ == "__main__":
    sys.exit(main())
