"""The satellites plugin's dataset on the DATA card (common/datasets.py): the
roster, refreshed by the install job when it is 3 days old; its age is the
newer of its build and its elements' (a KEPS reply applied from WINLINK)."""
import calendar
import os
import time

from oasis.common import paths
from oasis.plugins.satellites import roster as R


def roster():
    path = paths.data_dir() / "satellites" / "roster.json"
    doc = R.load(path)
    if not doc:
        return {"present": False}
    stamps = []
    for key in ("built_at", "tles_at"):
        try:
            stamps.append(calendar.timegm(time.strptime(doc[key], "%Y-%m-%dT%H:%M:%SZ")))
        except (KeyError, TypeError, ValueError):
            pass
    return {"present": True, "updated_at": max(stamps) if stamps else os.path.getmtime(path)}
