"""Band plans: their format, its validator, and the station's plan.

Ported from old oasis's common/band_plan.py. A plan is a flat list of entries
in Hz: bands, sub-band uses, spots, licence privileges and emission types.
web/js/band-plan.js works out everything drawn from it; RADIO's band strip and
the Lookup band-plan pages read the same plan.

A band plan is regulation (the FCC's in the US, ANCOM's in Romania), so it
comes only from the station's country pack (decided 2026-10-02): the pack's
manifest names it ("band_plans") and ships the file in configuration/<pack>/band-plans/.
Nobody loads one on the station. The US plan is built at development time
(tools-dev/build-band-plan).

validate() is for whoever writes a plan (the builder, a pack's author, the
tests): its messages are English sentences naming exactly what to fix, never
shown to an operator.
"""
import json
import re

from oasis.common import features, paths

SCHEMA = 1
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,39}$")
BAND_ID_RE = re.compile(r"^[a-z0-9][a-z0-9.-]{0,39}$")    # "1.25m" is a band's name
MAX_ENTRIES = 5000
MAX_BYTES = 2 * 1024 * 1024

# Closed lists: web/js/band-plan.js colours and names each kind, so a kind it
# does not know would be drawn in no colour with a raw code for a label.
BAND_KINDS = ("amateur", "broadcast", "aviation", "marine", "weather", "personal",
              "land-mobile", "ism", "navigation", "satellite-service", "public-safety")
USE_KINDS = ("cw", "ssb", "am", "digital", "beacon", "fm-simplex", "fm-repeater",
             "atv", "satellite", "mixed")
SPOT_KINDS = ("calling", "beacon", "channel")
LAYERS = ("band", "privilege", "emission", "use", "spot")
STATUSES = ("primary", "secondary")
TEXT_KEYS = ("label", "detail", "summary", "cite", "title")

# The validator's messages: for a plan's author, so English.
MESSAGES = {
    'bad_hz': 'entry {entry} ({layer}): {field} must be a whole number of Hz, found {found}.',
    'bad_id': 'id must be 2-40 lowercase letters, digits or hyphens; found {found}.',
    'bad_kind': 'entry {entry} ({layer}): kind {kind} is not one of: {allowed}.',
    'bad_layer': 'entry {entry}: layer {layer} is not one of: {allowed}.',
    'bad_marks': 'entry {entry} ({layer}): {field} must be a list of Hz.',
    'bad_notes': 'entry {entry} ({layer}): notes must be a list of text.',
    'bad_status': 'entry {entry} ({layer}): status must be one of: {allowed}.',
    'band_bad_id': 'entry {entry} ({layer}): id must be short lowercase text, found {found}.',
    'band_twice': 'entry {entry} (band): id {id} is already used by entry {first}.',
    'classes_required': 'entry {entry} ({layer}): classes must list at least one license class.',
    'entries_list': 'entries must be a list.',
    'entry_not_object': 'entry {entry}: must be an object.',
    'item_needs_id': '{field} {index}: needs an id (and a license class a label).',
    'item_twice': '{field} {index}: id {id} is used twice.',
    'itu_region': 'itu_region must be 1, 2 or 3; found {found}.',
    'label_required': 'entry {entry} ({layer}): label is required.',
    'lo_above_hi': 'entry {entry} ({layer}): lo {lo} is above hi {hi}.',
    'marks_order': 'entry {entry} ({layer}): {field} must be ascending and inside {lo}-{hi}.',
    'modes_required': 'entry {entry} ({layer}): modes must list at least one emission type.',
    'name_required': 'name is required.',
    'not_json': 'The file is not valid JSON: {error}',
    'not_list': '{field} must be a list.',
    'not_object': 'A band plan must be a JSON object.',
    'not_text': 'entry {entry} ({layer}): {field} must be text.',
    'outside_band': 'entry {entry} ({layer}): {lo}-{hi} is outside band {band} ({blo}-{bhi}).',
    'schema': 'schema must be {want}, found {found}.',
    'spot_width': 'entry {entry} ({layer}): a spot is one frequency, so lo and hi must be equal.',
    'too_large': 'The file is too large for a band plan ({size} bytes; the limit is {max}).',
    'too_many': 'A plan may hold at most {max} entries; this one has {count}.',
    'unknown_band': 'entry {entry} ({layer}): band {band} is not a band in this plan.',
    'unknown_class': 'entry {entry} ({layer}): license class {cls} is not declared in license_classes.',
    'unknown_source': 'entry {entry} ({layer}): source {source} is not declared in sources.',
}


# -- validation ---------------------------------------------------------------------

def _is_hz(v):
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0      # True is not a frequency


def _text(v):
    return isinstance(v, str) and v.strip() != ""


def validate(plan):
    """Every problem with plan, as sentences; empty means valid."""
    return [MESSAGES[code].format(**values) for code, values in _problems(plan)]


def _problems(plan):
    if not isinstance(plan, dict):
        return [("not_object", {})]
    errors = []
    if plan.get("schema") != SCHEMA:
        errors.append(("schema", {"want": SCHEMA, "found": plan.get("schema")}))
    if not isinstance(plan.get("id"), str) or not ID_RE.match(plan["id"]):
        errors.append(("bad_id", {"found": plan.get("id")}))
    if not _text(plan.get("name")):
        errors.append(("name_required", {}))
    if plan.get("itu_region") not in (None, 1, 2, 3):
        errors.append(("itu_region", {"found": plan.get("itu_region")}))
    source_ids = _ids(plan, "sources", errors, label=False)
    class_ids = _ids(plan, "license_classes", errors, label=True)
    entries = plan.get("entries")
    if not isinstance(entries, list):
        return errors + [("entries_list", {})]
    if len(entries) > MAX_ENTRIES:
        return errors + [("too_many", {"max": MAX_ENTRIES, "count": len(entries)})]
    bands = {}                                                # bands first: the other layers refer to them
    for i, e in enumerate(entries):
        if isinstance(e, dict) and e.get("layer") == "band" and isinstance(e.get("id"), str):
            if e["id"] in bands:
                errors.append(("band_twice", {"entry": i, "id": e["id"], "first": bands[e["id"]][0]}))
            else:
                bands[e["id"]] = (i, e)
    for i, e in enumerate(entries):
        errors.extend(_check_entry(i, e, bands, class_ids, source_ids))
    return errors


def _ids(plan, key, errors, label):
    """The ids declared in plan[key] (sources, license_classes)."""
    items, ids = plan.get(key, []), set()
    if not isinstance(items, list):
        errors.append(("not_list", {"field": key}))
        return ids
    for i, item in enumerate(items):
        if not isinstance(item, dict) or not _text(item.get("id")) or (label and not _text(item.get("label"))):
            errors.append(("item_needs_id", {"field": key, "index": i}))
            continue
        if item["id"] in ids:
            errors.append(("item_twice", {"field": key, "index": i, "id": item["id"]}))
        ids.add(item["id"])
    return ids


def _check_entry(i, e, bands, class_ids, source_ids):
    if not isinstance(e, dict):
        return [("entry_not_object", {"entry": i})]
    layer = e.get("layer")
    if layer not in LAYERS:
        return [("bad_layer", {"entry": i, "layer": layer, "allowed": ", ".join(LAYERS)})]
    at = {"entry": i, "layer": layer}
    out = []
    lo, hi = e.get("lo"), e.get("hi")
    for key, value in (("lo", lo), ("hi", hi)):
        if not _is_hz(value):
            out.append(("bad_hz", dict(at, field=key, found=value)))
    freqs_ok = not out
    if freqs_ok and lo > hi:
        out.append(("lo_above_hi", dict(at, lo=lo, hi=hi)))
        freqs_ok = False
    if e.get("source") is not None and e["source"] not in source_ids:
        out.append(("unknown_source", dict(at, source=e["source"])))
    out += [("not_text", dict(at, field=key)) for key in TEXT_KEYS if key in e and not isinstance(e[key], str)]

    def kind_in(allowed):
        if e.get("kind") not in allowed:
            out.append(("bad_kind", dict(at, kind=e.get("kind"), allowed=", ".join(allowed))))

    if layer == "band":
        kind_in(BAND_KINDS)
        if not isinstance(e.get("id"), str) or not BAND_ID_RE.match(e["id"]):
            out.append(("band_bad_id", dict(at, found=e.get("id"))))
        if not _text(e.get("label")):
            out.append(("label_required", at))
        if "status" in e and e["status"] not in STATUSES:
            out.append(("bad_status", dict(at, allowed=", ".join(STATUSES))))
        notes = e.get("notes")
        if notes is not None and (not isinstance(notes, list) or not all(isinstance(n, str) for n in notes)):
            out.append(("bad_notes", at))
        # Page hints: where a band wraps into rows, and boundary ticks inside one
        # segment's detail (70 cm at 426). RADIO ignores both.
        for key in ("row_breaks", "extra_ticks"):
            marks = e.get(key)
            if marks is None:
                continue
            if not isinstance(marks, list) or not all(_is_hz(m) for m in marks):
                out.append(("bad_marks", dict(at, field=key)))
            elif freqs_ok and (marks != sorted(marks) or any(not lo < m < hi for m in marks)):
                out.append(("marks_order", dict(at, field=key, lo=lo, hi=hi)))
        return out

    band = None
    if layer in ("use", "privilege", "emission") or e.get("band") is not None:
        if e.get("band") not in bands:
            out.append(("unknown_band", dict(at, band=e.get("band"))))
        else:
            band = bands[e["band"]][1]
    if layer in ("use", "spot"):
        kind_in(USE_KINDS if layer == "use" else SPOT_KINDS)
        if not _text(e.get("label")):
            out.append(("label_required", at))
        if layer == "spot" and freqs_ok and lo != hi:
            out.append(("spot_width", at))
    elif layer == "privilege":
        cls = e.get("classes")
        if not isinstance(cls, list) or not cls:
            out.append(("classes_required", at))
        else:
            out += [("unknown_class", dict(at, cls=c)) for c in cls if c not in class_ids]
    elif layer == "emission":
        modes = e.get("modes")
        if not isinstance(modes, list) or not modes or not all(_text(m) for m in modes):
            out.append(("modes_required", at))
    if band is not None and freqs_ok and _is_hz(band.get("lo")) and _is_hz(band.get("hi")):
        if lo < band["lo"] or hi > band["hi"]:
            out.append(("outside_band", dict(at, lo=lo, hi=hi, band=e["band"], blo=band["lo"], bhi=band["hi"])))
    return out


def parse_plan(text):
    """(plan, errors) from text a person supplied; size checked before parsing."""
    size = len(text if isinstance(text, bytes) else text.encode("utf-8"))
    if size > MAX_BYTES:
        return None, [MESSAGES["too_large"].format(size=size, max=MAX_BYTES)]
    try:
        plan = json.loads(text)
    except ValueError as exc:
        return None, [MESSAGES["not_json"].format(error=exc)]
    errors = validate(plan)
    return (None if errors else plan), errors


# -- the station's plan ------------------------------------------------------------------

def shipped():
    """{plan id: path} of the plans the installed country packs ship."""
    installed = features.installed_now()
    out = {}
    for pid, m in features.manifests().items():
        if pid in installed:
            for plan_id in m.get("band_plans", []):
                out[plan_id] = paths.config(pid, "band-plans", f"{plan_id}.json")
    return out


def load_plan(plan_id):
    """A shipped plan, or None (not shipped here, unreadable or invalid)."""
    path = shipped().get(plan_id) if isinstance(plan_id, str) else None
    try:
        plan = json.loads(path.read_text(encoding="utf-8")) if path else None
    except (OSError, ValueError):
        return None
    if not isinstance(plan, dict) or validate(plan) or plan.get("id") != plan_id:
        return None
    return plan


def as_of(plan_id):
    """The date the plan's regulation is as of (its sources' newest), "YYYY-MM-DD", or None."""
    plan = load_plan(plan_id)
    dates = [str(src.get("as_of")) for src in (plan or {}).get("sources", []) if src.get("as_of")]
    return max(dates) if dates else None


def station_plan_id():
    """The plan the station shows: its country pack's (the first, if it ships
    several); None when no installed pack ships one."""
    ids = sorted(shipped())
    return ids[0] if ids else None
