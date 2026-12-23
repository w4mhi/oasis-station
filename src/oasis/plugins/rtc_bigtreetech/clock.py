"""The panel's clock as the kernel shows it (sysfs, no sudo, no hwclock)."""
import time
from pathlib import Path

PREFIX = "rtc-pcf8563"


def read(sys_root="/sys", now=time.time):
    for d in sorted(Path(sys_root, "class", "rtc").glob("rtc*")):
        try:
            name = (d / "name").read_text().strip()
        except OSError:
            continue
        if not name.startswith(PREFIX):
            continue
        try:
            rtc = int((d / "since_epoch").read_text().strip())
        except (OSError, ValueError):          # the driver refuses: battery low or never set
            return {"present": True, "name": name, "valid": False, "rtc": None, "offset_s": None}
        return {"present": True, "name": name, "valid": True, "rtc": rtc, "offset_s": round(rtc - now(), 1)}
    return {"present": False, "name": None, "valid": False, "rtc": None, "offset_s": None}
