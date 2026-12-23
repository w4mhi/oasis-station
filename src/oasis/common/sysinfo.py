"""What the CPU and CORE cards show, read from /proc, /sys and vcgencmd.

Standard library only (old oasis used psutil: a compiled dependency and another
wheel per platform, for numbers the kernel already publishes as text).

CPU percentages need two readings. Each call compares /proc/stat with the
previous call, so the layout's 5-second snapshot gives a 5-second average. The
first call after a start has nothing to compare with and reports None, never a
made-up 0.

Anything that cannot be read is None: off Linux, on a box without the file, or
on a machine that is not a Pi (vcgencmd). None is "unknown", not "fine".
"""
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

PROC = Path("/proc")
THERMAL = Path("/sys/class/thermal/thermal_zone0/temp")
RTC = Path("/sys/class/rtc/rtc0")
COOLING = Path("/sys/class/thermal")
BOOT_ID = PROC / "sys/kernel/random/boot_id"
RTC_IN_STEP_S = 2           # the RTC counts whole seconds
TOP_PROCS = 6

_lock = threading.Lock()
_last = {"cpu": None, "procs": None, "at": None}


def _read(path):
    try:
        return Path(path).read_text()
    except OSError:
        return None


def parse_cpu_times(stat_text):
    """{"cpu": (busy, total), "cpu0": (...), ...} from /proc/stat."""
    out = {}
    for line in (stat_text or "").splitlines():
        if not line.startswith("cpu"):
            continue
        name, *fields = line.split()
        vals = [int(v) for v in fields[:8]]
        idle = vals[3] + (vals[4] if len(vals) > 4 else 0)       # idle + iowait
        total = sum(vals)
        out[name] = (total - idle, total)
    return out


def cpu_percent(prev, cur):
    """(overall, [per core]) between two readings, or (None, []) without both."""
    if not prev or not cur:
        return None, []

    def pct(key):
        if key not in prev or key not in cur:
            return None
        busy = cur[key][0] - prev[key][0]
        total = cur[key][1] - prev[key][1]
        return round(100.0 * busy / total, 1) if total > 0 else None

    cores = sorted((k for k in cur if k != "cpu"), key=lambda k: int(k[3:]))
    return pct("cpu"), [pct(k) for k in cores]


def parse_meminfo(text):
    fields = {}
    for line in (text or "").splitlines():
        key, _, rest = line.partition(":")
        parts = rest.split()
        if parts:
            fields[key] = int(parts[0]) * 1024
    total, avail = fields.get("MemTotal"), fields.get("MemAvailable")
    if not total or avail is None:
        return None
    return {"total": total, "used": total - avail, "pct": round(100.0 * (total - avail) / total, 1)}


def disk(path="/"):
    try:
        st = os.statvfs(path)
    except OSError:
        return None
    total = st.f_blocks * st.f_frsize
    free = st.f_bavail * st.f_frsize
    if not total:
        return None
    return {"total": total, "used": total - free, "pct": round(100.0 * (total - free) / total, 1)}


def temperature_c():
    raw = _read(THERMAL)
    try:
        return round(int(raw.strip()) / 1000.0, 1)
    except (AttributeError, ValueError):
        return None


def uptime_s():
    raw = _read(PROC / "uptime")
    try:
        return int(float(raw.split()[0]))
    except (AttributeError, ValueError, IndexError):
        return None


def load():
    try:
        avg1 = os.getloadavg()[0]
    except (OSError, AttributeError):
        return None
    cores = os.cpu_count() or 1
    return {"avg1": round(avg1, 2), "pct": round(100.0 * avg1 / cores, 1)}


THROTTLE_BITS = {0: "under_voltage", 1: "freq_capped", 2: "throttled", 3: "soft_temp"}


def parse_throttled(text):
    """vcgencmd get_throttled -> {"now": {...}, "ever": {...}, "now_any", "ever_any", "raw"}."""
    if not text or "=" not in text:
        return None
    raw = text.strip().split("=", 1)[1]
    try:
        bits = int(raw, 16)
    except ValueError:
        return None
    now = {name: bool(bits & (1 << b)) for b, name in THROTTLE_BITS.items()}
    ever = {name: bool(bits & (1 << (b + 16))) for b, name in THROTTLE_BITS.items()}
    return {"now": now, "ever": ever, "now_any": any(now.values()),
            "ever_any": any(ever.values()), "raw": raw}


def throttle():
    tool = shutil.which("vcgencmd") or ("/usr/bin/vcgencmd" if Path("/usr/bin/vcgencmd").exists() else None)
    if not tool:
        return None
    try:
        r = subprocess.run([tool, "get_throttled"], capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.SubprocessError):
        return None
    return parse_throttled(r.stdout) if r.returncode == 0 else None


def _proc_times():
    """{pid: (name, cpu_ticks, rss_bytes)} for every process."""
    page = os.sysconf("SC_PAGE_SIZE") if hasattr(os, "sysconf") else 4096
    out = {}
    for d in PROC.iterdir() if PROC.is_dir() else []:
        if not d.name.isdigit():
            continue
        stat = _read(d / "stat")
        if not stat:
            continue
        try:
            name = stat[stat.index("(") + 1:stat.rindex(")")]
            fields = stat[stat.rindex(")") + 2:].split()
            out[int(d.name)] = (name, int(fields[11]) + int(fields[12]), int(fields[21]) * page)
        except (ValueError, IndexError):
            continue
    return out


def top_procs(prev, cur, elapsed_s, mem_total):
    """The busiest processes between two readings: [{"name", "cpu", "mem"}]."""
    if not prev or not cur or not elapsed_s or not mem_total:
        return []
    hz = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
    rows = []
    for pid, (name, ticks, rss) in cur.items():
        before = prev.get(pid)
        if before is None or before[0] != name:
            continue
        cpu = 100.0 * (ticks - before[1]) / hz / elapsed_s
        rows.append({"name": name, "cpu": round(cpu, 1), "mem": round(100.0 * rss / mem_total, 1)})
    rows.sort(key=lambda r: (r["cpu"], r["mem"]), reverse=True)
    return rows[:TOP_PROCS]


def rtc(base=RTC, now=time.time):
    """The RTC the kernel set the clock from at boot, as the GPS card shows it:
    {"name", "battery_v", "charging", "offset_s"}, or None with no RTC (a Pi 4).

    Read as the operator from sysfs (no hwclock, no root). battery_v is the Pi
    5's cell (0.0: no cell; None: a chip that does not report one, a DS3231).
    offset_s is RTC minus system clock; within RTC_IN_STEP_S they agree.
    charging is True only if trickle charging was ever turned on: it is off
    unless the operator says the cell is rechargeable (a CR2032 charged can
    vent, and the two read the same voltage)."""
    name = _read(base / "name")
    if not name:
        return None
    try:
        offset = int((base / "since_epoch").read_text()) - int(now())
    except (OSError, ValueError):
        offset = None

    def microvolts(field):
        try:
            return int((base / field).read_text())
        except (OSError, ValueError):
            return None
    cell, charge = microvolts("battery_voltage"), microvolts("charging_voltage")
    return {"name": name.strip(), "offset_s": offset,
            "battery_v": None if cell is None else round(cell / 1e6, 2),
            "charging": bool(charge)}


def fan(base=COOLING):
    """The kernel's fan (a Pi 5's "pwm-fan", a HAT's "gpio-fan"), as the CPU
    tile's glyph shows it: {"state", "max", "rpm"}, or None with no such fan.
    state is the level the kernel commands; rpm the tachometer (None without
    one): evidence the air moves, never a guess (old oasis's rule). A gpio-fan
    has none: its hwmon rpm is the overlay's speed table, not a measurement."""
    for dev in sorted(base.glob("cooling_device*")):
        kind = (_read(dev / "type") or "").strip()
        if kind not in ("pwm-fan", "gpio-fan"):
            continue
        try:
            state, top = int(_read(dev / "cur_state")), int(_read(dev / "max_state"))
        except (TypeError, ValueError):
            return None
        rpm = None
        for f in sorted((dev / "device").glob("hwmon/hwmon*/fan1_input") if kind == "pwm-fan" else []):
            try:
                rpm = int(f.read_text())
            except (OSError, ValueError):
                pass
        return {"state": state, "max": top, "rpm": rpm}
    return None


def wireless_quality_pct(text):
    """0-100 for the first associated interface in /proc/net/wireless, else None.

    Read from the kernel at no cost (no scan, no sudo). None is not 0: 0 is an
    interface with no link; "unknown" is a different statement."""
    for line in (text or "").splitlines()[2:]:
        iface, sep, rest = line.partition(":")
        cols = rest.split()
        if not sep or not iface.strip() or len(cols) < 2:
            continue
        try:
            quality = float(cols[1].rstrip("."))
        except ValueError:
            continue
        if quality > 0:
            return max(0, min(100, round(quality / 70.0 * 100)))
    return None


def wifi_signal(path="/proc/net/wireless"):
    """The Wi-Fi link's quality, 0-100, or None: a reading, sampled with the
    rest of the masthead (the Wi-Fi pill used to ask for it through sudo every
    30 s). From the kernel, no scan, no privilege."""
    try:
        with open(path) as f:
            return wireless_quality_pct(f.read())
    except OSError:
        return None


def snapshot():
    """Everything the CPU and CORE cards draw, as one document."""
    now = time.monotonic()
    cpu_now = parse_cpu_times(_read(PROC / "stat"))
    procs_now = _proc_times()
    mem = parse_meminfo(_read(PROC / "meminfo"))
    with _lock:
        cpu, cores = cpu_percent(_last["cpu"], cpu_now)
        elapsed = now - _last["at"] if _last["at"] else None
        procs = top_procs(_last["procs"], procs_now, elapsed, mem and mem["total"])
        _last.update(cpu=cpu_now, procs=procs_now, at=now)
    return {
        "cpu_pct": cpu, "cpu_cores": cores, "cpu_temp_c": temperature_c(),
        "ram": mem, "disk": disk("/"), "load": load(), "uptime_s": uptime_s(),
        "throttle": throttle(), "top_procs": procs, "rtc": rtc(), "wifi_signal": wifi_signal(), "fan": fan(),
    }


def boot_id():
    """This boot's id from the kernel: a transmitting service started by an
    operator runs in that boot only; a reboot asked for in it is pending until
    the next. Off Linux, one id per process."""
    try:
        return BOOT_ID.read_text().strip()
    except OSError:
        return f"process-{os.getpid()}"
