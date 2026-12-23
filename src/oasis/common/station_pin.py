"""The station's master PIN (station access, 2026-10-22): where it lives and
whether one is set. Its hash is root's (/etc/oasis/pin, 0600, by the oasis-pin
helper); its folder is readable, so anyone may ask whether a PIN is set."""
from pathlib import Path

PIN_FILE = Path("/etc/oasis/pin")
MIN_LEN, MAX_LEN = 6, 12            # oasis-pin's own rule (a root copy imports nothing of ours)
TRIES_DIR = Path("/var/lib/oasis")     # oasis-pin's count of wrong tries
LINK = Path("/usr/local/sbin/oasis-pin")


def is_set(pin_file=PIN_FILE):
    return Path(pin_file).exists()


def valid(pin):
    return pin.isdigit() and pin.isascii() and MIN_LEN <= len(pin) <= MAX_LEN
