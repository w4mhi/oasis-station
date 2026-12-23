"""A paired radio's Serial Port over Bluetooth, dialled as the operator: a plain
RFCOMM socket, no rfcomm bind, no root. The channel is asked of the radio at
each dial (live info, never a setting: TH-D75 2, Mobilinkd TNC3 6). Stdlib only.
"""
import re
import socket
import subprocess

CONNECT_S = 20


def serial_channel(text):
    """The RFCOMM channel of the Serial Port record (0x1101) in `sdptool
    browse` output, or None. The TH-D75's Headset is another record, on 1."""
    for record in re.split(r"\n\s*\n", text or ""):
        classes = re.search(r"Service Class ID List:(.*?)(?:\n\S|\Z)", record, re.S)
        if classes and "(0x1101)" in classes.group(1):
            m = re.search(r"Channel: (\d+)", record)
            if m:
                return int(m.group(1))
    return None


def ask_channel(mac):
    for _ in range(2):                   # one refusal sat inside a good browse on .46
        try:
            out = subprocess.run(["sdptool", "browse", mac], capture_output=True, text=True, timeout=15)
        except (OSError, subprocess.TimeoutExpired):
            continue
        ch = serial_channel(out.stdout + out.stderr)
        if ch is not None:
            return ch
    return None


def connect(mac, channel, timeout=CONNECT_S):
    """The connected socket; OSError when the radio does not answer."""
    sock = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
    sock.settimeout(timeout)
    try:
        sock.connect((mac, channel))
    except OSError:
        sock.close()
        raise
    sock.settimeout(None)
    return sock
