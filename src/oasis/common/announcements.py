"""What the station says aloud, and when: each owner's own
configuration/<owner>/announcements.json, assembled here for the speech
plugin's player (the page reads them in /api/layout). The words are not here:
`say` names a key in the owner's language file, whose text may carry the
voice's tags (<morse hz=620>VVV</morse>, <chime/>, <pause ms=1000/>).

    {"announcements": [{"id": "pass.ten", "on": true, "say": "satellites.say.pass",
                        "fields": ["name", "el"], "lead_s": 600, ...}]}

on: false is an announcement the code can make and the station ships silent;
on is the shipped file's alone. Whether one is heard is each feature's own
ANNOUNCE on what it tracks, and SOUND on the screen.
A number of seconds ends in _s; what each means is its owner's. sample: the
values Setup's TEST says the message with, in the voice's words.

The operator's changes (Setup, Speech) are the station's, never written here:
data/<owner>/announcements.json, {"<id>": {"<x>_s", "text"}}, only what
differs (an "on" kept from before is ignored). text replaces the language key's message for this station. A change
to an announcement that no longer ships is ignored.
"""
import json
import os
import re
import tempfile

from oasis.common import paths

FILE = "announcements.json"
KEYS = {"id", "on", "say", "fields", "tag", "at", "sample"}
TEXT_MAX = 300
SECONDS_MAX = 86400
PLACEHOLDER = re.compile(r"\{(\w+)\}")
VOICE_TAG = re.compile(r"</?([a-zA-Z]+)[^>]*>")
VOICE_TAGS = {"morse", "chime", "pause"}


class Invalid(ValueError):
    pass


def validate(owner, doc):
    """The owner's announcements, or Invalid naming what is wrong."""
    rows = doc.get("announcements") if isinstance(doc, dict) else None
    if not isinstance(rows, list):
        raise Invalid(f"{owner}: no announcements list")
    seen = set()
    for row in rows:
        rid = row.get("id") if isinstance(row, dict) else None
        if not isinstance(rid, str) or not rid or rid in seen:
            raise Invalid(f"{owner}: a missing or repeated id ({rid!r})")
        seen.add(rid)
        if not isinstance(row.get("on"), bool):
            raise Invalid(f"{owner}.{rid}: on must be true or false")
        if not isinstance(row.get("say"), str) or not row["say"].startswith(f"{owner}.say."):
            raise Invalid(f"{owner}.{rid}: say must be one of {owner}.say.*")
        if not all(isinstance(f, str) for f in row.get("fields", [])):
            raise Invalid(f"{owner}.{rid}: fields are names")
        for key, value in row.items():
            if key.endswith("_s"):
                if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
                    raise Invalid(f"{owner}.{rid}: {key} is a number of seconds")
            elif key not in KEYS:
                raise Invalid(f"{owner}.{rid}: unknown key {key}")
        if not isinstance(row.get("sample", {}), dict):
            raise Invalid(f"{owner}.{rid}: sample is a value for each field")
    return rows


def own(owner):
    """An owner's announcements ([] when it ships none), ids as written."""
    path = paths.config(owner, FILE)
    if not path.is_file():
        return []
    return validate(owner, json.loads(path.read_text()))


# -- the station's changes ---------------------------------------------------------------

def _station_path(owner):
    return paths.data_dir() / owner / FILE


def changes(owner):
    """{id: {key: value}}: what the operator changed, as kept."""
    try:
        doc = json.loads(_station_path(owner).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in doc.items() if isinstance(v, dict)} if isinstance(doc, dict) else {}


def check(row, change):
    """A change to a shipped row, cleaned: only the row's own times and text.
    Invalid names the key that is wrong."""
    out = {}
    for key, value in (change or {}).items():
        if key.endswith("_s") and key in row:
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= SECONDS_MAX:
                raise Invalid(key)
        elif key == "text":
            if not isinstance(value, str) or not value.strip() or len(value) > TEXT_MAX:
                raise Invalid("text")
            if not set(PLACEHOLDER.findall(value)) <= set(row.get("fields", [])):
                raise Invalid("text_fields")
            if not {t.lower() for t in VOICE_TAG.findall(value)} <= VOICE_TAGS or "<" in VOICE_TAG.sub("", value):
                raise Invalid("text_tags")
            value = value.strip()
        else:
            raise Invalid(key)
        if value != row.get(key):
            out[key] = value
    return out


def effective(owner):
    """The owner's announcements as the station says them: shipped, with the
    operator's changes over them; "changed" lists what differs."""
    kept = changes(owner)
    rows = []
    for row in own(owner):
        try:
            mine = check(row, {k: v for k, v in (kept.get(row["id"]) or {}).items() if k != "on"})
        except Invalid:
            mine = {}                               # a change the code no longer accepts: the shipped row
        rows.append(dict(row, **mine, changed=sorted(mine)))
    return rows


def save(owner, rid, change):
    """Keep the operator's change to one announcement (None: back to shipped); the row as it is now."""
    row = next((r for r in own(owner) if r["id"] == rid), None)
    if row is None:
        raise Invalid("id")
    kept = {k: v for k, v in changes(owner).items() if any(r["id"] == k for r in own(owner))}
    mine = check(row, change) if change is not None else {}
    if mine:
        kept[rid] = mine
    else:
        kept.pop(rid, None)
    path = _station_path(owner)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".announcements.")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(kept, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)
    return dict(row, **mine, changed=sorted(mine))


def assembled(owners, shipped=False):
    """Every announcement of these owners as the station says it, in their order:
    ids become <owner>.<id>. shipped: each row carries its shipped values too (Setup)."""
    out = []
    for owner in owners:
        base = {r["id"]: r for r in own(owner)} if shipped else {}
        for row in effective(owner):
            full = dict(row, id=f"{owner}.{row['id']}", owner=owner)
            if shipped:
                full["shipped"] = {k: base[row["id"]].get(k) for k in row["changed"]}
            out.append(full)
    return out
