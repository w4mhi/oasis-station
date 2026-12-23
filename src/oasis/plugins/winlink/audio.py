"""Winlink's audio on a port whose modem is OASIS's own Direwolf (the kind's
`audio` in hardware.json: the DRAWS, the DRA-Pi): Direwolf's RX level, the
capture level's trim, a dBFS meter of the card, and a test frame. The pure
parts are here; the provider (link.py) and the routes call them.

Direwolf prints a level only for a frame it decoded:

  N0CALL audio level = 41(11/6)    __|||||__
  Audio input level is too low.  Increase so most stations are around 50.
  [0.3] N0CALL>N0CALM-10:(RR res, n(r)=3, f=1)

A level counts only with the received frame after it ([C.S], C the channel);
our own transmit ([CL]) and any other line drop it. The warning sits between
the two and belongs to that frame's channel (.46, 2026-10-08: old oasis's
rule, any line between drops it, lost exactly the readings that warned).
"""
import array
import json
import math
import re
import socket
import subprocess
import urllib.error
import urllib.request

from oasis.common import devices, hardware, usbaudio

LEVEL = re.compile(r"^(?P<call>\S+) audio level = (?P<level>\d+)\((?P<mark>\d+)/(?P<space>\d+)\)")
FRAME = re.compile(r"^\[(?P<ch>\d+)\.\d+\]")
WARN = re.compile(r"^Audio input level is too (?P<dir>high|low)")
# A press is 3 dB: the card's raw steps for it (`raw_step`) up to its top (`raw_max`).
# The DRAWS's ADC Level is 0.5 dB a step (6, 64), the DRA-Pi's Capture 1.5 dB (2, 31).
STEP_RAW = 6
RAW_MAX = 64
FLOOR_DBFS = -120.0
CLIP = 32700
SILENT_DBFS = -70.0
CAPTURE_FRAMES = 14400          # 0.3 s at 48 kHz
KISS_BASE = 8001
TEST_DEST = "APDW17"
TEST_INFO = "OASIS TEST"
TEST_FRAMES = 2                 # queued together, Direwolf sends them in one keying:
TEST_INFO_LEN = 200             # 2 x (200 + 18) bytes at 1200 baud is about 3 s on the air


# -- where: the port Winlink is on ---------------------------------------------------

def target(conn):
    """{device, port, channel, ptt, kind, card, pcm, channels, control, tnc_unit} when
    Winlink is on a port whose modem is ours; {"modem": "radio"} on a TNC that is its
    own modem (a Bluetooth TNC); None when no radio feeds it."""
    fed = devices.feeder(conn, "winlink")
    if not fed:
        return None
    device_id, port = fed
    kind = devices.device(conn, device_id)["kind"]
    spec = hardware.kinds().get(kind, {})
    if not spec.get("chain"):
        return None
    slot = devices.slot_of(conn, device_id) or 0              # a CAT radio's chain is its slot's
    audio = hardware.audio(kind, slot)
    if not audio:
        return {"modem": "radio"}
    dev = devices.device(conn, device_id)
    audio = placed(audio, dev)
    entry = next((p for p in spec.get("ports", []) if p["id"] == port), {})
    return {"device": device_id, "port": port, "kind": kind, "channel": entry.get("channel", 0),
            "ptt": _ptt(kind, entry, dev["params"]), "slot": slot, "params": dev["params"], **audio}


def _ptt(kind, entry, params):
    """The port's own PTT line (gpio12); keyed through CAT; or, with no CAT
    (an HT on a DigiRig), the interface's own line (rts)."""
    if entry.get("ptt"):
        return entry["ptt"]
    if entry.get("with"):
        return "cat" if hardware.with_port(kind, entry["id"], params) else params.get("ptt")
    return None


def placed(audio, device, find=usbaudio.card_beside, at=usbaudio.card_at):
    """A card found by its place ("beside:cat", a DigiRig's; "self", a DigiRig Lite's
    own USB socket): its index, and its shared capture by that number; no "control"
    when it has none to trim."""
    out = {k: v for k, v in audio.items() if not (k == "control" and v is None)}
    card = str(out.get("card") or "")
    if card.startswith("beside:") or card == "self":
        n = (at(device.get("identity") or "") if card == "self"
             else find(usbaudio.port_tty(device.get("identity") or "", card[7:])))
        out["card"] = None if n is None else str(n)
        out["pcm"] = None if n is None else out["pcm"].replace("{card}", str(n))
    return out


# -- Direwolf's level, from its journal ----------------------------------------------

class Pairing:
    """Journal records in (MESSAGE, __REALTIME_TIMESTAMP); readings out:
    {channel, level, mark, space, at, warning}."""

    def __init__(self):
        self.level, self.warning = None, None

    def feed(self, record):
        msg = record.get("MESSAGE")
        if not isinstance(msg, str):
            self.level = self.warning = None
            return None
        msg = msg.strip()
        m = LEVEL.match(msg)
        if m:
            at = int(record.get("__REALTIME_TIMESTAMP") or 0) / 1e6
            self.level, self.warning = {k: int(m[k]) for k in ("level", "mark", "space")} | {"at": at}, None
            return None
        w = WARN.match(msg)
        if w and self.level:
            self.warning = w["dir"]
            return None
        f = FRAME.match(msg)
        reading, warning = self.level, self.warning
        self.level = self.warning = None
        if f and reading:
            return dict(reading, channel=int(f["ch"]), warning=warning)
        return None


# -- the dBFS meter ------------------------------------------------------------------

def levels(pcm, channels):
    """S16_LE interleaved bytes -> [{channel, rms_dbfs, peak, clipping, silent}], each channel apart."""
    samples = array.array("h")
    samples.frombytes(pcm[:len(pcm) - len(pcm) % (2 * channels)])
    out = []
    for ch in range(channels):
        mine = samples[ch::channels]
        if not mine:
            out.append({"channel": ch, "rms_dbfs": FLOOR_DBFS, "peak": 0, "clipping": False, "silent": True})
            continue
        rms = math.sqrt(sum(s * s for s in mine) / len(mine))
        dbfs = max(FLOOR_DBFS, 20 * math.log10(rms / 32768)) if rms > 0 else FLOOR_DBFS
        peak = max(abs(s) for s in mine)
        out.append({"channel": ch, "rms_dbfs": round(dbfs, 1), "peak": peak, "clipping": peak >= CLIP,
                    "silent": dbfs <= SILENT_DBFS})
    return out


def capture(audio, run=None):
    """0.3 s of the card through its shared capture (the modem keeps listening)."""
    run = run or subprocess.run
    if not audio.get("pcm"):
        raise OSError("no sound card beside the radio")
    argv = ["arecord", "-D", audio["pcm"], "-f", "S16_LE", "-r", "48000", "-c", str(audio["channels"]),
            "-s", str(CAPTURE_FRAMES), "-t", "raw", "-q", "-"]
    r = run(argv, capture_output=True, timeout=5)
    if r.returncode != 0:
        raise OSError((r.stderr or b"").decode("utf-8", "replace").strip()[:200] or f"arecord exited {r.returncode}")
    return levels(r.stdout, audio["channels"])


# -- the trim ------------------------------------------------------------------------
# A control "cat:<item>" is a CAT radio's menu level (0..255, the menu's %),
# set by oasis-cat on loopback (the cat plugin's port), never by amixer.
# "param:<name>": the device's own live setting is the level (a DigiRig's rx_gain: its CM108's
# capture, 1 dB a step from -12): read from the setting, a trim sets the card and keeps the
# setting, so STATION, RADIO's LEVELS and this trim are one value.
PARAM = "param:"
CM108_CAPTURE = "Mic Capture Volume"
CAT = "cat:"
CAT_BASE = 8094                 # oasis-cat's port for slot 0; a radio in slot n is on 8094 + n


def cat_url(slot=0):
    return f"http://127.0.0.1:{CAT_BASE + slot}/control"


def _cat(op, item, value=None, post=None, slot=0):
    body = {"op": op, "item": item, **({} if value is None else {"value": value})}
    if post is None:
        req = urllib.request.Request(cat_url(slot), data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                out = json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as exc:
            out = json.loads(exc.read() or b"{}")
        except (urllib.error.URLError, ValueError) as exc:
            raise OSError(f"oasis-cat: {exc}") from exc
    else:
        out = post(body)
    if not out.get("ok"):
        raise OSError(f"oasis-cat: {out.get('error')}")
    return out["result"]


def cat_level(raw):
    return {"raw": raw, "db": None, "pct": round(raw * 100 / 255)}


def read_cat(control, post=None, slot=0):
    """{0: {raw, db None, pct}} of a CAT radio's menu level, read now."""
    value = _cat("menu_read", control[len(CAT):], post=post, slot=slot)["value"]
    if not (len(value) == 4 and value.isdigit()):
        raise OSError(f"{control}: {value!r}")
    return {0: cat_level(int(value))}


MIXER = re.compile(r"^\s*Front (?P<side>Left|Right): .*?(?P<raw>\d+) \[\d+%\] \[(?P<db>-?[\d.]+)dB\]", re.M)


def param_level(audio, raw):
    db = hardware.kinds().get(audio.get("kind"), {}).get("params", {}).get(audio["control"][len(PARAM):], {}).get("db")
    return {"raw": raw, "db": db[0] + raw * db[1] if db else None}


def read_param(audio):
    name = audio["control"][len(PARAM):]
    default = hardware.kinds().get(audio.get("kind"), {}).get("params", {}).get(name, {}).get("default", 0)
    return {0: param_level(audio, (audio.get("params") or {}).get(name, default))}


def read_control(audio, run=None, which="control", post=None):
    """{channel: {"raw", "db"}} of the capture control, read now (which="tx_control": the transmit level)."""
    if audio[which].startswith(PARAM):
        return read_param(audio)
    if audio[which].startswith(CAT):
        return read_cat(audio[which], post, audio.get("slot", 0))
    run = run or subprocess.run
    r = run(["amixer", "-c", audio["card"], "sget", audio["control"]], capture_output=True, text=True, timeout=5)
    if r.returncode != 0:
        raise OSError((r.stderr or r.stdout).strip()[:200])
    out = {}
    for m in MIXER.finditer(r.stdout):
        out[0 if m["side"] == "Left" else 1] = {"raw": int(m["raw"]), "db": float(m["db"])}
    if audio["channels"] == 1:                   # a mono port on a stereo control: its left side
        out = {k: v for k, v in out.items() if k == 0}
    if len(out) != audio["channels"]:
        raise OSError(f"{audio['control']}: {len(out)} channels read")
    return out


def trimmed(raw, step, raw_step=STEP_RAW, raw_max=RAW_MAX):
    """(new raw, clamped): a press is raw_step raw steps, within 0..raw_max."""
    new = raw + raw_step * step
    if new < 0:
        return 0, "min"
    if new > raw_max:
        return raw_max, "max"
    return new, None


def trim_param(audio, step, run, keep, post=None):
    """A press on a live setting: the setting kept (oasis-state), the card set at once, and the
    radio's oasis-cat told, so its next capture keeps the new value (no CAT running: nothing to tell)."""
    now = read_param(audio)[0]["raw"]
    new, clamped = trimmed(now, step, audio.get("raw_step", 3), audio.get("raw_max", 35))
    if new != now:
        keep(audio["device"], {audio["control"][len(PARAM):]: new})
        if audio.get("card") is not None:
            for name, value in (("Auto Gain Control", "off"), (CM108_CAPTURE, str(new))):
                run(["amixer", "-q", "-c", str(audio["card"]), "cset", f"name={name}", value],
                    capture_output=True, text=True, timeout=5)
        try:
            _cat("card_gain", None, new, post, audio.get("slot", 0))
        except OSError:
            pass
    return {"control": {0: param_level(audio, new)}, "clamped": clamped}


def trim(audio, channel, step, run=None, which="control", post=None, keep=None):
    """One press on one channel, from the value read just now; the other kept.
    {channel: {raw, db}, "clamped"}; nothing written at a limit. keep(device, params):
    how a live setting is stored (oasis-state's set_params)."""
    if audio[which].startswith(PARAM):
        return trim_param(audio, step, run or subprocess.run, keep, post)
    if audio[which].startswith(CAT):
        now = read_cat(audio[which], post, audio.get("slot", 0))
        new, clamped = trimmed(now[0]["raw"], step, audio["raw_step"], audio["raw_max"])
        if new == now[0]["raw"]:
            return {"control": now, "clamped": clamped}
        got = _cat("menu_level", audio[which][len(CAT):], new, post, audio.get("slot", 0))["value"]
        return {"control": {0: cat_level(got)}, "clamped": clamped}
    run = run or subprocess.run
    now = read_control(audio, run)
    raw = now[channel]["raw"]
    new, clamped = trimmed(raw, step, audio.get("raw_step", STEP_RAW), audio.get("raw_max", RAW_MAX))
    if new == raw:
        return {"control": now, "clamped": clamped}
    # A mono port's one value sets both sides of the control alike.
    values = [str(new if ch == channel else now[ch]["raw"]) for ch in sorted(now)]
    r = run(["amixer", "-c", audio["card"], "sset", audio["control"], "--", ",".join(values)],
            capture_output=True, text=True, timeout=5)
    if r.returncode != 0:
        raise OSError((r.stderr or r.stdout).strip()[:200])
    return {"control": read_control(audio, run), "clamped": clamped}


# -- the test frame ------------------------------------------------------------------

def _address(call, last, command):
    base, _, ssid = call.upper().partition("-")
    out = bytes((ord(c) << 1) for c in base.ljust(6)[:6])
    return out + bytes([(0x80 if command else 0) | 0x60 | (int(ssid or 0) << 1) | (1 if last else 0)])


def ui_frame(call, info=TEST_INFO, dest=TEST_DEST):
    """An AX.25 UI frame from call to dest, no path, PID 0xF0."""
    return _address(dest, False, True) + _address(call, True, False) + b"\x03\xf0" + info.encode("ascii")


def kiss(frame):
    """KISS data frame, port 0 (Direwolf's port per channel picks the channel)."""
    body = frame.replace(b"\xdb", b"\xdb\xdd").replace(b"\xc0", b"\xdb\xdc")
    return b"\xc0\x00" + body + b"\xc0"


def test_frames(call):
    """The test: TEST_FRAMES frames, each TEST_INFO_LEN characters, numbered."""
    out = []
    for n in range(1, TEST_FRAMES + 1):
        head = f"{TEST_INFO} {n}/{TEST_FRAMES} {call} "
        out.append(ui_frame(call, (head + "0123456789" * TEST_INFO_LEN)[:TEST_INFO_LEN]))
    return out


def send_test(channel, call, kiss_base=KISS_BASE, connect=socket.create_connection):
    """One write: the frames reach Direwolf together and go out in one transmission."""
    with connect(("127.0.0.1", kiss_base + channel), timeout=5) as s:
        s.sendall(b"".join(kiss(f) for f in test_frames(call)))
