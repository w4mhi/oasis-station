"""The Bluetooth TNC's link: the radio's RFCOMM Serial Port as a pty, for
kissattach (oasis-btkiss-attach) to make the kernel AX.25 port `btk`. Run by
oasis-btkiss as the operator: a plain RFCOMM socket, no rfcomm bind, no root
(decided 2026-10-01, measured on .46 with the TH-D75 and the Mobilinkd).

    python3 -m oasis.plugins.ax25.btkiss        # what the unit runs

The radio is the device ax25-configure recorded for the port (DEVICE_FILE),
dialled by common/rfcomm. Ends when the link drops (the radio off, out of
range): kissattach goes with it, and the reconciler starts it again.
The radio must be in KISS mode. Stdlib only.
"""
import json
import os
import select
import sys
import tty

from oasis.common.rfcomm import ask_channel, connect

PORT = "btk"
DEVICE_FILE = f"/run/oasis-ax25/{PORT}.device"
LINK = "/run/oasis-btkiss/kiss"


def radio(path=DEVICE_FILE):
    with open(path, encoding="utf-8") as f:
        return str(json.load(f).get("identity") or "").upper()


def publish(slave_name, link=LINK):
    tmp = link + ".new"
    try:
        os.unlink(tmp)
    except FileNotFoundError:
        pass
    os.symlink(slave_name, tmp)
    os.replace(tmp, link)


def pump(sock, master):
    """Bytes both ways until the radio's side closes. The slave stays open
    here too, so the pty never reads EIO while kissattach reopens it."""
    while True:
        ready, _, _ = select.select([sock, master], [], [])
        if sock in ready:
            data = sock.recv(4096)
            if not data:
                return
            os.write(master, data)
        if master in ready:
            try:
                data = os.read(master, 4096)
            except OSError:
                continue
            if data:
                sock.sendall(data)


def main():
    try:
        mac = radio()
    except (OSError, ValueError) as exc:
        print(f"oasis-btkiss: no radio recorded for {PORT} ({exc})", file=sys.stderr)
        return 1
    ch = ask_channel(mac)
    if ch is None:
        print(f"oasis-btkiss: {mac} offers no Serial Port (off, out of range or not paired)", file=sys.stderr)
        return 1
    try:
        sock = connect(mac, ch)
    except OSError as exc:
        print(f"oasis-btkiss: {mac} channel {ch}: {exc}", file=sys.stderr)
        return 1
    master, slave = os.openpty()
    tty.setraw(slave)
    publish(os.ttyname(slave))
    print(f"oasis-btkiss: {mac} channel {ch} on {os.ttyname(slave)}", flush=True)
    try:
        pump(sock, master)
    except OSError as exc:
        print(f"oasis-btkiss: link lost: {exc}", file=sys.stderr)
    else:
        print("oasis-btkiss: the radio closed the link", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
