"""The US pack's datasets on the DATA card (common/datasets.py): the FCC
licence database (refreshed by the pack's install job at 14 days; large),
RepeaterBook (the operator's own upload, never refreshed) and the band plan
(shipped)."""
from datetime import datetime

from oasis.common import band_plan, userfiles
from oasis.countries.us import fcc

REPEATERBOOK = "repeaterbook.csv"


def fcc_db():
    st = fcc.status()
    if not st["present"] or not st["built_at"]:
        return {"present": False}
    return {"present": True, "updated_at": datetime.fromisoformat(st["built_at"]).timestamp()}


def repeaterbook():
    path = userfiles.root_dir("repeaterbook") / REPEATERBOOK
    return {"present": True, "updated_at": path.stat().st_mtime} if path.is_file() else {"present": False}


def plan():
    return {"present": True, "as_of": band_plan.as_of("us-fcc")}
