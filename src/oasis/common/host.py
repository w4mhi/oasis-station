"""DIAG's HOST: the machine OASIS runs on, read as the operator (no root, no
lshw: Pi OS does not ship it, and without root it leaves parts out).

/proc, /sys, the boot config, `lsblk`, `ip` and, on a Pi, `vcgencmd`. An
inventory read on a look, never polled: the live values (temperature, load)
stay the CPU tile's and safety's. Every part that cannot be read is None,
never a guess. Every reader takes its roots, so tests run on a fake tree.
"""
import json
import os
import platform
import re
import shutil
import subprocess
import time
from pathlib import Path

from oasis.common import hardware, sysinfo

# The ARM core by its part number (/proc/cpuinfo names none on ARM).
ARM_PARTS = {"0xd03": "Cortex-A53", "0xd04": "Cortex-A35", "0xd05": "Cortex-A55", "0xd07": "Cortex-A57",
             "0xd08": "Cortex-A72", "0xd09": "Cortex-A73", "0xd0a": "Cortex-A75", "0xd0b": "Cortex-A76",
             "0xd0c": "Neoverse-N1", "0xd0d": "Cortex-A77", "0xd41": "Cortex-A78"}
VOLTS = ("core", "sdram_c", "sdram_i", "sdram_p")
BOOT_CONFIGS = ("/boot/firmware/config.txt", "/boot/config.txt")
SELF_POWERED = 0x40             # bmAttributes: the device has its own supply
HUB_CLASS = "09"


def _read(path):
    try:
        return Path(path).read_text(errors="replace").strip()
    except OSError:
        return None


def _bytes(path):
    try:
        return Path(path).read_bytes().rstrip(b"\0").decode("utf-8", "replace").strip()
    except OSError:
        return None


def _int(text, base=10):
    try:
        return int(str(text).strip(), base)
    except (TypeError, ValueError):
        return None


def _run(args, timeout=3):
    if not shutil.which(args[0]) and not Path(args[0]).is_absolute():
        return None
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def _printable(text):
    """A serial some devices report as noise (a touch screen's) is no serial."""
    return text if text and all(31 < ord(c) < 127 for c in text) else None


def _cpuinfo(proc):
    out = {}
    for line in (_read(Path(proc) / "cpuinfo") or "").splitlines():
        key, _, value = line.partition(":")
        out.setdefault(key.strip(), value.strip())
    return out


# -- the board, the processor, memory, the system ----------------------------------------

def board(proc="/proc", dt="/proc/device-tree", sys_root="/sys"):
    info = _cpuinfo(proc)
    model = _bytes(Path(dt) / "model")
    pi = bool(model and model.startswith("Raspberry Pi"))
    if not model:
        dmi = Path(sys_root) / "class/dmi/id"
        model = " ".join(filter(None, (_read(dmi / "sys_vendor"), _read(dmi / "product_name")))) or None
    return {"model": model, "pi": pi, "revision": info.get("Revision"), "serial": _printable(info.get("Serial"))}


def cpu(proc="/proc", sys_root="/sys"):
    info = _cpuinfo(proc)
    name = info.get("model name") or ARM_PARTS.get((info.get("CPU part") or "").lower())
    base = Path(sys_root) / "devices/system/cpu"
    cores = []
    for d in sorted(base.glob("cpu[0-9]*"), key=lambda p: int(p.name[3:])):
        f = d / "cpufreq"
        khz = [_int(_read(f / n)) for n in ("scaling_cur_freq", "cpuinfo_min_freq", "cpuinfo_max_freq")]
        cores.append({"mhz": khz[0] // 1000 if khz[0] else None, "min": khz[1] // 1000 if khz[1] else None,
                      "max": khz[2] // 1000 if khz[2] else None})
    if not cores:
        return None
    return {"model": name, "arch": platform.machine(), "cores": cores,
            "min": min((c["min"] for c in cores if c["min"]), default=None),
            "max": max((c["max"] for c in cores if c["max"]), default=None),
            "governor": _read(base / "cpu0/cpufreq/scaling_governor")}


def memory(proc="/proc"):
    fields = {}
    for line in (_read(Path(proc) / "meminfo") or "").splitlines():
        key, _, rest = line.partition(":")
        if rest.split():
            fields[key] = int(rest.split()[0]) * 1024
    if "MemTotal" not in fields:
        return None
    swaps = [ln.split()[0] for ln in (_read(Path(proc) / "swaps") or "").splitlines()[1:] if ln.split()]
    kind = "zram" if swaps and all("zram" in s for s in swaps) else "file" if swaps else None
    return {"ram": fields["MemTotal"], "available": fields.get("MemAvailable"),
            "swap": fields.get("SwapTotal", 0), "swap_free": fields.get("SwapFree", 0), "swap_kind": kind}


def _os_name(etc="/etc"):
    for line in (_read(Path(etc) / "os-release") or "").splitlines():
        if line.startswith("PRETTY_NAME="):
            return line.split("=", 1)[1].strip().strip('"')
    return None


def parse_firmware(text):
    """`vcgencmd version`'s first line ("2026/05/26 16:01:25") -> "2026-05-26"."""
    m = re.match(r"\s*(\d{4})/(\d\d)/(\d\d)", text or "")
    if m:
        return "-".join(m.groups())
    m = re.match(r"\s*([A-Z][a-z]{2})\s+(\d+)\s+(\d{4})", text or "")
    if m:
        try:
            return time.strftime("%Y-%m-%d", time.strptime(" ".join(m.groups()), "%b %d %Y"))
        except ValueError:
            return None
    return None


def system(pi, etc="/etc"):
    return {"os": _os_name(etc), "kernel": platform.release(), "python": platform.python_version(),
            "firmware": parse_firmware(_vc("version")) if pi else None, "up_s": sysinfo.uptime_s()}


# -- power (a Pi's firmware) --------------------------------------------------------------

def _vc(*args):
    tool = shutil.which("vcgencmd") or ("/usr/bin/vcgencmd" if Path("/usr/bin/vcgencmd").exists() else None)
    return _run([tool, *args]) if tool else None


def parse_volts(text):
    """"volt=0.8566V" or "EXT5V_V volt(24)=4.99016000V" -> 0.8566."""
    m = re.search(r"=\s*([\d.]+)V", text or "")
    return float(m.group(1)) if m else None


def power(pi):
    if not pi:
        return None
    flags = sysinfo.throttle()
    volts = {v: parse_volts(_vc("measure_volts", v)) for v in VOLTS}
    if flags is None and not any(volts.values()):
        return None
    return {"flags": flags, "supply_v": parse_volts(_vc("pmic_read_adc", "EXT5V_V")),
            "volts": {k: v for k, v in volts.items() if v is not None}}


# -- USB ---------------------------------------------------------------------------------

def usb_budget(model, max_current=None):
    """mA the Pi's ports may give together, or None when not known (not a Pi)."""
    model = model or ""
    if model.startswith("Raspberry Pi 5"):
        return 1600 if max_current == "1" else 600
    if model.startswith(("Raspberry Pi 4", "Raspberry Pi 3")):
        return 1200
    return None


def _kinds_usb(kinds):
    """({(vid, pid): kind}, {(vid, pid): kind}) for single devices and for a kind's own hub."""
    one, hubs = {}, {}
    for kind, spec in kinds.items():
        detect = spec.get("detect") or {}
        for vid, pid in detect.get("usb", []):
            one[(vid, pid)] = kind
        if detect.get("usb_tree"):
            hubs[tuple(detect["usb_tree"]["hub"])] = kind
    return one, hubs


def _identity(spec, dev):
    how = spec.get("identity")
    if how == "usb.port":
        return dev["port"]
    if how == "usb.serial":
        return dev["serial"]
    return None


def usb(sys_root="/sys", kinds=None):
    base = Path(sys_root) / "bus/usb/devices"
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return None
    kinds = kinds if kinds is not None else hardware.kinds()
    one, hubs = _kinds_usb(kinds)
    buses, devices = {}, []
    for name in names:
        d = base / name
        if re.fullmatch(r"usb\d+", name):
            ver = (_read(d / "version") or "").strip()
            buses[int(name[3:])] = {"bus": int(name[3:]), "usb": ver.split(".")[0] if ver else None,
                                    "speed": _int(_read(d / "speed")), "devices": []}
            continue
        if not re.fullmatch(r"\d+-\d+(\.\d+)*", name):
            continue
        vid, pid = (_read(d / "idVendor") or "").lower(), (_read(d / "idProduct") or "").lower()
        if not vid:
            continue
        attrs = _int(_read(d / "bmAttributes"), 16) or 0
        devices.append({"port": name, "vid": vid, "pid": pid, "maker": _read(d / "manufacturer"),
                        "product": _read(d / "product"), "serial": _printable(_read(d / "serial")),
                        "speed": _int(_read(d / "speed")), "ma": _int((_read(d / "bMaxPower") or "").rstrip("mA")),
                        "hub": _read(d / "bDeviceClass") == HUB_CLASS, "self_powered": bool(attrs & SELF_POWERED),
                        "kind": None, "identity": None, "part_of": None})
    by_port = {d["port"]: d for d in devices}
    for d in devices:
        kind = one.get((d["vid"], d["pid"]))
        if kind:
            d["kind"], d["identity"] = kind, _identity(kinds[kind], d)
        if d["hub"] and (d["vid"], d["pid"]) in hubs:
            d["kind"] = hubs[(d["vid"], d["pid"])]
    for d in devices:
        parent = by_port.get(d["port"].rsplit(".", 1)[0]) if "." in d["port"] else None
        if parent and parent["hub"] and parent["kind"] in hubs.values():
            d["part_of"], d["kind"] = parent["kind"], None
        # Drawn from the Pi: on a root port, or behind hubs that have no supply of their own.
        up, d["from_pi"] = d["port"], True
        while "." in up:
            up = up.rsplit(".", 1)[0]
            if by_port.get(up, {}).get("self_powered"):
                d["from_pi"] = False
        buses.setdefault(int(d["port"].split("-")[0]), {"bus": int(d["port"].split("-")[0]), "usb": None,
                                                          "speed": None, "devices": []})["devices"].append(d)
    declared = sum(d["ma"] or 0 for d in devices if d["from_pi"])
    return {"buses": [buses[b] for b in sorted(buses)], "declared_ma": declared}


# -- boards, the header, sound -----------------------------------------------------------

def sound(proc="/proc", kinds=None):
    text = _read(Path(proc) / "asound/cards")
    if text is None:
        return None
    kinds = kinds if kinds is not None else hardware.kinds()
    cards = []
    for m in re.finditer(r"^\s*(\d+)\s+\[(\S+)\s*\]:\s*(.*?)\s*\n\s*(.*)$", text, re.M):
        cid = m.group(2)
        kind = None
        for k, spec in kinds.items():
            rule = (spec.get("detect") or {}).get("alsa")
            if rule and (cid in rule.get("ids", []) or (rule.get("contains") and rule["contains"] in cid.lower())):
                kind = k
        cards.append({"index": int(m.group(1)), "id": cid, "name": m.group(4).strip(), "kind": kind})
    return cards


def boot_config(paths=BOOT_CONFIGS):
    """The overlays and parameters config.txt loads, as written (an empty `dtoverlay=` is the reset, left out)."""
    for p in paths:
        text = _read(p)
        if text is None:
            continue
        overlays, params = [], []
        for line in text.splitlines():
            key, eq, value = line.strip().partition("=")
            if not eq or not value.strip():
                continue
            if key == "dtoverlay" and value not in overlays:
                overlays.append(value)
            elif key == "dtparam" and value not in params:
                params.append(value)
        return {"path": p, "overlays": overlays, "params": params}
    return None


def header(dev="/dev", sys_root="/sys"):
    names = sorted(os.listdir(dev)) if Path(dev).is_dir() else []
    pick = lambda rx: [n for n in names if re.fullmatch(rx, n)]     # noqa: E731
    return {"i2c": pick(r"i2c-\d+"), "spi": pick(r"spidev\d+\.\d+"), "uart": pick(r"tty(AMA|S|SC)\d+"),
            "bluetooth": sorted(os.listdir(Path(sys_root) / "class/bluetooth")) if (Path(sys_root) / "class/bluetooth").is_dir() else []}


# -- disks and the network ---------------------------------------------------------------

def _disk_kind(dev, sys_root):
    tran = dev.get("tran")
    if tran == "nvme":
        return "nvme"
    if tran == "usb":
        return "usb"
    if (dev.get("name") or "").startswith("mmcblk"):
        return "emmc" if _read(Path(sys_root) / "block" / dev["name"] / "device/type") == "MMC" else "sd"
    if tran == "sata":
        return "hdd" if str(dev.get("rota")) in ("1", "True", "true") else "ssd"
    return tran or None


def parse_lsblk(text, sys_root="/sys"):
    try:
        rows = json.loads(text or "")["blockdevices"]
    except (ValueError, KeyError, TypeError):
        return None
    out = []
    for d in rows:
        if d.get("type") != "disk" or (d.get("name") or "").startswith(("zram", "loop", "mmcblk0boot", "ram")):
            continue
        parts = [{"name": p["name"], "fstype": p.get("fstype"), "mount": p.get("mountpoint"), "size": _int(p.get("size"))}
                 for p in d.get("children", []) if p.get("type") == "part"]
        out.append({"name": d["name"], "model": (d.get("model") or "").strip() or None, "kind": _disk_kind(d, sys_root),
                    "size": _int(d.get("size")), "removable": str(d.get("rm")) in ("1", "True", "true"), "parts": parts})
    return out


def disks(sys_root="/sys"):
    return parse_lsblk(_run(["lsblk", "-J", "-b", "-o", "NAME,SIZE,TYPE,TRAN,MODEL,FSTYPE,MOUNTPOINT,ROTA,RM"]), sys_root)


def network(sys_root="/sys"):
    base = Path(sys_root) / "class/net"
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return None
    addrs = {}
    try:
        for i in json.loads(_run(["ip", "-j", "addr"]) or "[]"):
            addrs[i.get("ifname")] = [a["local"] for a in i.get("addr_info", []) if a.get("family") == "inet"]
    except ValueError:
        pass
    out = []
    for name in names:
        n = base / name
        if not (n / "device").exists():
            continue                        # lo, the AX.25 ports, bridges: not hardware
        driver = os.path.basename(os.path.realpath(n / "device/driver")) if (n / "device/driver").exists() else None
        speed = _int(_read(n / "speed"))
        out.append({"name": name, "driver": driver, "mac": _read(n / "address"), "up": _read(n / "operstate") == "up",
                    "wireless": (n / "wireless").exists() or (n / "phy80211").exists(),
                    "mbps": speed if speed and speed > 0 else None, "ipv4": addrs.get(name, [])})
    return out


# -- all of it ---------------------------------------------------------------------------

def _safe(fn, *args):
    try:
        return fn(*args)
    except Exception:           # noqa: BLE001 - one unreadable part never hides the rest
        return None


def read():
    b = _safe(board) or {"model": None, "pi": False, "revision": None, "serial": None}
    u = _safe(usb)
    if u is not None:
        u["budget_ma"] = usb_budget(b["model"], (_vc("get_config", "usb_max_current_enable") or "").strip().partition("=")[2] or None
                                    if b["pi"] else None)
    return {"at": time.time(), "board": b, "cpu": _safe(cpu), "memory": _safe(memory), "system": _safe(system, b["pi"]),
            "power": _safe(power, b["pi"]), "usb": u, "sound": _safe(sound), "boot_config": _safe(boot_config),
            "header": _safe(header), "disks": _safe(disks), "network": _safe(network)}
