"""RTL-SDR primitives every receiving service shares (the APRS feed now; NWR,
the receiver and satellites later). Ported from old oasis's common/sdr_rx.py
with its two lessons, each found on a station:

  - a SERIAL IS NOT AN INDEX. rtl_fm / rtl_sdr -d try the text as an index
    first: "00000001" opens index 1, another dongle on another antenna (.31,
    2026-09-23: the APRS feed opened the ADS-B dongle and died -6). The serial
    is what is stored; it is resolved to an index at every start.
  - "-g auto" is not automatic gain: rtl_fm reads it with atof(), which is 0 dB
    (a quarter of the level, measured). Automatic gain is -g left out.

A dongle can hang on the bus: still enumerated, its serial in sysfs, but
librtlsdr reads its strings as empty, so its serial matches no index. A USB
reset brings it back as a replug does; device_args tries one, at most once a
minute per dongle.
"""
import array
import os
import sys
import time

USB = "/sys/bus/usb/devices"
RTL_IDS = {("0bda", "2832"), ("0bda", "2838")}     # hardware.json's rtl-sdr
USBDEVFS_RESET = 0x5514                             # _IO('U', 20)
RESET_GAP_S = 60
SETTLE_S = (0.5, 1.0, 1.5, 2.0)                    # librtlsdr asked again after a reset
_reset_at = {}



# librtlsdr's enum rtlsdr_tuner, named as it prints them ("Found Rafael Micro R820T tuner").
TUNERS = {1: "Elonics E4000", 2: "Fitipower FC0012", 3: "Fitipower FC0013", 4: "FCI FC2580",
          5: "Rafael Micro R820T", 6: "Rafael Micro R828D"}


def _lib():
    import ctypes
    import ctypes.util
    lib = ctypes.CDLL(ctypes.util.find_library("rtlsdr") or "librtlsdr.so.0")
    lib.rtlsdr_open.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_uint32]
    lib.rtlsdr_get_tuner_type.argtypes = [ctypes.c_void_p]
    lib.rtlsdr_close.argtypes = [ctypes.c_void_p]
    return lib


def _strings(lib):
    """[(index, manufacturer, product, serial)] as each dongle reports them, none opened."""
    import ctypes
    out = []
    for i in range(int(lib.rtlsdr_get_device_count())):
        words = [ctypes.create_string_buffer(256) for _ in range(3)]
        if lib.rtlsdr_get_device_usb_strings(i, *words) == 0:
            out.append((i, *(w.value.decode("ascii", "replace").strip() for w in words)))
    return out


def enumerate_devices(lib=None):
    """[(index, serial)] from librtlsdr WITHOUT opening anything (rtl_test opens
    device 0, and blocks on a busy one: a diagnostic turned into an outage)."""
    return [(i, serial) for i, _m, _p, serial in _strings(lib or _lib())]


def usb_words(lib=None):
    """{serial: (manufacturer, product)}: what each dongle says it is, read without opening it."""
    return {serial: (maker, product) for _i, maker, product, serial in _strings(lib or _lib())}


def tuner(index, lib=None):
    """The tuner chip librtlsdr finds on the dongle at index, as it names it; None when it
    cannot be opened (a service holds it). Opens it for a moment: a free dongle only."""
    import ctypes
    lib = lib or _lib()
    dev = ctypes.c_void_p()
    if lib.rtlsdr_open(ctypes.byref(dev), index) != 0:
        return None
    try:
        kind = int(lib.rtlsdr_get_tuner_type(dev))
    finally:
        lib.rtlsdr_close(dev)
    return TUNERS.get(kind, f"tuner type {kind}")


def pick_index(serial, devices):
    """The index carrying serial, or None when it is not there: failing loudly
    beats opening somebody else's radio."""
    want = str(serial or "").strip()
    return next((i for i, found in devices or () if want and str(found).strip() == want), None)


def _read(path, name):
    with open(os.path.join(path, name)) as f:
        return f.read().strip()


def on_bus(serial, root=USB):
    """(bus, device) numbers of the RTL-SDR whose descriptor in sysfs carries
    serial (the kernel's copy: nothing is opened), or None."""
    want = str(serial or "").strip()
    try:
        names = os.listdir(root)
    except OSError:
        return None
    for name in names:
        path = os.path.join(root, name)
        try:
            if (_read(path, "idVendor"), _read(path, "idProduct")) in RTL_IDS and _read(path, "serial") == want:
                return int(_read(path, "busnum")), int(_read(path, "devnum"))
        except (OSError, ValueError):
            continue
    return None


def reset_usb(bus, dev):
    """A USB reset of one device, as its operator (plugdev may write the node)."""
    import fcntl
    try:
        fd = os.open(f"/dev/bus/usb/{bus:03d}/{dev:03d}", os.O_WRONLY)
    except OSError:
        return False
    try:
        fcntl.ioctl(fd, USBDEVFS_RESET, 0)
        return True
    except OSError:
        return False
    finally:
        os.close(fd)


def _index(serial, enumerate):
    try:
        return pick_index(serial, enumerate())
    except OSError:
        return None                     # no librtlsdr: nothing can open it either


def device_args(serial, enumerate=enumerate_devices, bus=on_bus, reset=reset_usb,
                sleep=time.sleep, clock=time.monotonic):
    """["-d", index] for a serial. None when the dongle is not plugged in, or is
    and does not answer even after a reset (missing() says which)."""
    index = _index(serial, enumerate)
    if index is None and serial:
        where = bus(serial)
        last = _reset_at.get(serial)
        if where is not None and (last is None or clock() - last >= RESET_GAP_S):
            _reset_at[serial] = clock()
            if reset(*where):
                print(f"rtl-sdr {serial} did not answer: reset it on USB {where[0]}-{where[1]}",
                      file=sys.stderr, flush=True)
                for wait in SETTLE_S:
                    sleep(wait)
                    index = _index(serial, enumerate)
                    if index is not None:
                        break
    return None if index is None else ["-d", str(index)]


def missing(serial, bus=on_bus):
    """Why device_args gave None, for a service's journal."""
    if bus(serial) is not None:
        return f"rtl-sdr {serial} is plugged in but does not answer: unplug it and plug it back in"
    return f"rtl-sdr {serial} is not plugged in"


def gain_args(gain):
    """[] for automatic gain (never "-g auto"), ["-g", value] otherwise."""
    text = "" if gain is None else str(gain).strip()
    return [] if not text or text.lower() == "auto" else ["-g", text]


def scale_s16(pcm, vol):
    """(rtl_fm's int16 LE audio times vol, clipped; its level 0-100). TUNE and FEED
    share it, so FEED sends GrayWolf what TUNE gave direwolf."""
    a = array.array("h")
    a.frombytes(pcm[:len(pcm) - len(pcm) % 2])
    if sys.byteorder == "big":
        a.byteswap()
    out = array.array("h", (max(-32767, min(32767, round(s * vol))) for s in a))
    level = round(100 * (max(out) - min(out)) / 2 / 32767) if out else 0
    if sys.byteorder == "big":
        out.byteswap()
    return out.tobytes(), level
