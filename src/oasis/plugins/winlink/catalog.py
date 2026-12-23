"""Winlink's catalog of inquiries, as the Inquiry Server sends it (LIST): fixed
columns, Latin-1. Kept in data/winlink/catalog.json, read by
CHOOSE in WINLINK. Stdlib only."""
import re

from oasis.common import jsonfile, paths

# CATEGORY  INQUIRY_ID  "SUBJECT"  SIZE  ORIGINATED  [G]; a long subject runs into SIZE.
_ITEM = re.compile(r'^(\S+)\s+(\S+)\s+"(.*?)"\s*(\d+)\s+(\d{4}/\d\d/\d\d)')
_MODIFIED = re.compile(r"^Global_Modified:\s*(\d{4}/\d\d/\d\d)")


def path():
    return paths.data_dir() / "winlink" / "catalog.json"


def decode(raw):
    """The reply's text: Latin-1 when it comes as bytes (Tucum\\xe1n), never an error."""
    return raw.decode("latin-1") if isinstance(raw, (bytes, bytearray)) else str(raw or "")


def parse(text):
    """{"modified": "YYYY/MM/DD" or None, "items": [{"cat", "id", "subject", "size", "originated"}]}."""
    modified, items = None, []
    for line in decode(text).splitlines():
        m = _MODIFIED.match(line)
        if m:
            modified = m.group(1)
            continue
        m = _ITEM.match(line)
        if m:
            cat, iid, subject, size, orig = m.groups()
            items.append({"cat": cat, "id": iid, "subject": subject.strip(), "size": int(size), "originated": orig})
    return {"modified": modified, "items": items}


def load():
    doc = jsonfile.read_json(str(path()), default=None)
    return doc if isinstance(doc, dict) and isinstance(doc.get("items"), list) else None


def save(doc, received):
    jsonfile.write_json(str(path()), {**doc, "received": received})


def sizes(ids, doc=None):
    """The catalog's size of each ID asked for, summed; None when one is not in it."""
    known = {i["id"]: i["size"] for i in (doc or load() or {}).get("items", [])}
    found = [known.get(i) for i in ids]
    return None if any(s is None for s in found) else sum(found)
