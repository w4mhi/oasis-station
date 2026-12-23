"""The winlink plugin's dataset on the DATA card (common/datasets.py): Pat's
list of RMS gateways (rmslist.json in Pat's data folder), which Pat itself
downloads from winlink.org; refreshed at 30 days by asking Pat for a new one,
as the operator."""
import subprocess
from pathlib import Path

TIMEOUT_S = 180


def rmslist_path(home=None):
    return Path(home or Path.home()) / ".local" / "share" / "pat" / "rmslist.json"


def rmslist():
    path = rmslist_path()
    return {"present": True, "updated_at": path.stat().st_mtime} if path.is_file() else {"present": False}


def refresh_rmslist(run=subprocess.run):
    """pat rmslist --force-download: True when Pat wrote a new list."""
    before = rmslist().get("updated_at")
    try:
        r = run(["pat", "rmslist", "--force-download"], capture_output=True, timeout=TIMEOUT_S)
    except (OSError, subprocess.SubprocessError):
        return False
    after = rmslist().get("updated_at")
    return r.returncode == 0 and after is not None and after != before
