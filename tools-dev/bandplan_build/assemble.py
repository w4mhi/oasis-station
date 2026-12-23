"""tools-dev/bandplan_build/assemble.py -- assemble the us-fcc band plan.

Ported from old oasis's common/band_plan_build.py; it ran on the station
there. Two inputs, one output:

  RULES    47 CFR 97.301 and 97.305 as eCFR XML: fetched now, or the committed
           snapshot (sources/ecfr). Band edges and privileges come ONLY from here.
  CURATED  sources/us-amateur.json: the voluntary sub-band uses, calling
           frequencies and page hints; sources/us-services.json: the other
           services RADIO shows. Both in MHz, read as exact decimals.

The curated files are checked against the rules, never trusted: a use or spot
outside every 97.301 range of its band is an error (1.25 m is 219-220 and
222-225; a sub-band drawn at 221 would be where no amateur may transmit).
"""
import hashlib
import json
import os
import tempfile
from collections import namedtuple
from decimal import Decimal, InvalidOperation

from oasis.common import band_plan as BP
from bandplan_build import fcc as F

Rules = namedtuple("Rules", "xml_301 xml_305 as_of fetched_at origin")
PLAN_ID = "us-fcc"

PLAN_NAME = "United States (FCC)"
GENERATED_BY = "build-band-plan"
SECTIONS = ("97.301", "97.305")
SNAPSHOT_MANIFEST = "SNAPSHOT.json"
CLASS_LABELS = {"technician": ("Technician", "Tech"), "general": ("General", "General"),
                "advanced": ("Advanced", "Advanced"), "extra": ("Amateur Extra", "Extra")}
SNAPSHOT_COMMENT = (
    "Snapshot of 47 CFR 97.301 and 97.305 from the eCFR versioner API. The offline "
    "rules tools-dev/build-band-plan builds from unless it fetches. Refresh with "
    "tools-dev/build-band-plan --fetch --update-snapshot. US Government work, public domain.")


# ── units ────────────────────────────────────────────────────────────────────
_MHZ = Decimal(10) ** 6


def mhz(value):
    """Exact Hz from MHz given as text or Decimal. Floats are refused: 223.64
    as a float is 223.63999999999999, and a sub-band one Hz off its neighbour
    is a gap on the page."""
    if isinstance(value, float):
        raise ValueError(f"{value!r} MHz must be read as an exact decimal, not a float")
    try:
        hz = Decimal(str(value)) * _MHZ
    except InvalidOperation:
        raise ValueError(f"{value!r} is not a frequency in MHz") from None
    if hz != hz.to_integral_value() or hz < 0:
        raise ValueError(f"{value!r} MHz is not a whole number of Hz")
    return int(hz)


def _fmt(hz):
    return format((Decimal(hz) / _MHZ).normalize(), "f")


# ── the curated file ─────────────────────────────────────────────────────────
def load_curated(text):
    """Parse us-amateur.json and convert every frequency to Hz.

    parse_float=Decimal is what makes this exact: json's default turns 223.64
    into a binary float before any code here can see the digits.
    """
    try:
        doc = json.loads(text, parse_float=Decimal)
    except ValueError as exc:
        raise ValueError(f"the curated band file is not valid JSON: {exc}") from None
    if not isinstance(doc, dict) or doc.get("unit") != "MHz":
        raise ValueError('the curated band file must be an object with "unit": "MHz"')
    source = doc.get("source")
    if not isinstance(source, dict) or not source.get("id"):
        raise ValueError("the curated band file needs a source with an id")
    bands = doc.get("bands")
    if not isinstance(bands, list):
        raise ValueError("the curated band file needs a bands list")
    for i, b in enumerate(bands):
        if not isinstance(b, dict) or not isinstance(b.get("id"), str):
            raise ValueError(f"curated band {i} needs an id")
        where = f"curated band {b['id']!r}"
        try:
            for key in ("row_breaks", "extra_ticks"):
                if key in b:
                    b[key] = [mhz(v) for v in b[key]]
            for u in b.setdefault("uses", []):
                u["lo"], u["hi"] = mhz(u["lo"]), mhz(u["hi"])
            for s in b.setdefault("spots", []):
                s["freq"] = mhz(s["freq"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"{where}: {exc}") from None
    return doc


# ── the services file ────────────────────────────────────────────────────────
# The RTL-SDR's range: what the services file covers (the receiver's RtlSource).
TUNER_LO_HZ = 24_000_000
TUNER_HI_HZ = 1_766_000_000


def load_services(text):
    """Parse us-services.json and convert every frequency to Hz, like load_curated."""
    try:
        doc = json.loads(text, parse_float=Decimal)
    except ValueError as exc:
        raise ValueError(f"the services file is not valid JSON: {exc}") from None
    if not isinstance(doc, dict) or doc.get("unit") != "MHz":
        raise ValueError('the services file must be an object with "unit": "MHz"')
    if not isinstance(doc.get("sources"), list) or not isinstance(doc.get("bands"), list):
        raise ValueError("the services file needs sources and bands lists")
    try:
        for i, b in enumerate(doc["bands"]):
            if not isinstance(b, dict) or not isinstance(b.get("id"), str):
                raise ValueError(f"service band {i} needs an id")
            b["lo"], b["hi"] = mhz(b["lo"]), mhz(b["hi"])
            b.setdefault("overlaps", [])
            for sp in b.setdefault("spots", []):
                sp["freq"] = mhz(sp["freq"])
        for sp in doc.setdefault("spots", []):
            sp["freq"] = mhz(sp["freq"])
    except (KeyError, TypeError) as exc:
        raise ValueError(f"the services file has an entry without a frequency: {exc}") from None
    return doc


def _service_entries(services, amateur_bands):
    """(entries, sources, errors) for the services layer.

    OVERLAPS ARE DECLARED, NOT DISCOVERED. Two allocations sharing spectrum is
    normal (ISM 915 sits on 33 cm; ISM 27.12 on CB), and a typo that puts a band
    on top of another looks exactly like it. So every overlap must be named in
    `overlaps` -- by the service band, or by either side of a service/service
    pair -- and a name that no longer overlaps anything is an error too, so the
    declarations cannot quietly outlive the numbers they describe.
    """
    errors, entries = [], []
    bands = services["bands"]
    amateur_ids = {b["id"] for b in amateur_bands}
    everything = [(b["id"], b["lo"], b["hi"], True) for b in amateur_bands] + \
                 [(b["id"], b["lo"], b["hi"], False) for b in bands]
    declared = {b["id"]: set(b.get("overlaps") or []) for b in bands}
    seen = set()
    for b in bands:
        bid = b["id"]
        if bid in amateur_ids:
            errors.append(f"service band {bid!r} reuses an amateur band id")
        if bid in seen:
            errors.append(f"service band {bid!r} appears twice")
        seen.add(bid)
        if b.get("kind") == "amateur":
            errors.append(f"service band {bid!r}: the services file may not declare amateur bands; "
                          "those come from 47 CFR 97.301")
        if b["lo"] < TUNER_LO_HZ or b["hi"] > TUNER_HI_HZ:
            errors.append(f"service band {bid!r} {_fmt(b['lo'])}-{_fmt(b['hi'])} MHz is outside the "
                          f"tuner's {_fmt(TUNER_LO_HZ)}-{_fmt(TUNER_HI_HZ)} MHz")
        actual = {oid for oid, lo, hi, _ in everything if oid != bid and b["lo"] < hi and b["hi"] > lo}
        for oid in sorted(actual):
            is_amateur = oid in amateur_ids
            if oid in declared[bid] or (not is_amateur and bid in declared.get(oid, ())):
                continue
            errors.append(f"service band {bid!r} overlaps {oid!r} without declaring it in overlaps")
        for oid in sorted(declared[bid] - actual):
            errors.append(f"service band {bid!r} declares an overlap with {oid!r}, which it does not overlap")
        band = {"layer": "band", "kind": b.get("kind"), "id": bid, "label": b.get("label", bid),
                "lo": b["lo"], "hi": b["hi"], "source": b.get("source")}
        for key in ("title", "detail", "cite"):
            if key in b:
                band[key] = b[key]
        entries.append(band)
        for sp in b["spots"]:
            entries.append(_spot(sp, bid, sp.get("source", b.get("source"))))
    for sp in services["spots"]:
        if not TUNER_LO_HZ <= sp["freq"] <= TUNER_HI_HZ:
            errors.append(f"service spot {sp.get('label')!r} at {_fmt(sp['freq'])} MHz is outside the tuner")
        entries.append(_spot(sp, None, sp.get("source")))
    return entries, [dict(src) for src in services["sources"]], errors


def _spot(sp, band_id, source):
    e = {"layer": "spot", "kind": sp.get("kind"), "label": sp.get("label"),
         "detail": sp.get("detail", ""), "lo": sp["freq"], "hi": sp["freq"], "source": source}
    if band_id is not None:
        e["band"] = band_id
    if "cite" in sp:
        e["cite"] = sp["cite"]
    return e


# ── assembly ─────────────────────────────────────────────────────────────────
def _inside(lo, hi, spans):
    return any(slo <= lo and hi <= shi for slo, shi in spans)


def _spans_text(spans):
    return ", ".join(f"{_fmt(lo)}-{_fmt(hi)}" for lo, hi in spans)


def build_plan(rules, curated, built_at, services=None):
    """(plan, errors, skipped). The plan is only fit to write when errors is empty.

    `services` is load_services() of us-services.json, or None for a plan with
    amateur bands only.
    """
    fcc_entries, edges, skipped = F.to_entries(rules.xml_301, rules.xml_305)
    errors = []
    if not edges:
        errors.append("the 47 CFR 97.301 text produced no amateur bands; "
                      "the rule text or its markup has changed")

    curated_ids = [b["id"] for b in curated["bands"]]
    left_out = sorted(set(edges) - set(curated_ids), key=lambda b: edges[b][0][0])
    if left_out:
        skipped.append("FCC bands not in the curated amateur file, not shown: "
                       + ", ".join(left_out))

    src_id = curated["source"]["id"]
    bands, layers = [], []
    for b in curated["bands"]:
        bid = b["id"]
        spans = edges.get(bid)
        if not spans:
            if edges:
                errors.append(f"curated band {bid!r} is not an amateur band in "
                              "47 CFR 97.301 (ITU Region 2)")
            continue
        band = {"layer": "band", "kind": "amateur", "id": bid, "label": b.get("label", bid),
                "lo": spans[0][0], "hi": spans[-1][1], "source": F.SOURCE_301}
        for key in ("title", "status", "summary", "notes", "row_breaks", "extra_ticks"):
            if key in b:
                band[key] = b[key]
        bands.append(band)
        for u in b["uses"]:
            if not _inside(u["lo"], u["hi"], spans):
                errors.append(f"{bid}: use {u.get('label')!r} {_fmt(u['lo'])}-{_fmt(u['hi'])} MHz "
                              f"is outside the 47 CFR 97.301 ranges of {bid} ({_spans_text(spans)} MHz)")
            layers.append({"layer": "use", "band": bid, "kind": u.get("kind"),
                           "label": u.get("label"), "detail": u.get("detail", ""),
                           "lo": u["lo"], "hi": u["hi"], "source": src_id})
        for s in b["spots"]:
            if not _inside(s["freq"], s["freq"], spans):
                errors.append(f"{bid}: spot {s.get('label')!r} at {_fmt(s['freq'])} MHz "
                              f"is outside the 47 CFR 97.301 ranges of {bid} ({_spans_text(spans)} MHz)")
            layers.append({"layer": "spot", "band": bid, "kind": s.get("kind"),
                           "label": s.get("label"), "detail": s.get("detail", ""),
                           "lo": s["freq"], "hi": s["freq"], "source": src_id})

    service_entries, service_sources = [], []
    if services is not None:
        service_entries, service_sources, service_errors = _service_entries(services, bands)
        errors.extend(service_errors)

    shown = set(curated_ids)
    rules_meta = {"as_of": rules.as_of, "fetched_at": rules.fetched_at, "origin": rules.origin,
                  "license": "public domain (US Government work)"}
    plan = {
        "schema": BP.SCHEMA,
        "id": PLAN_ID,
        "name": PLAN_NAME,
        "itu_region": 2,
        "generated_by": GENERATED_BY,
        "built_at": built_at,
        "sources": [
            dict(id=F.SOURCE_301, title="47 CFR 97.301", **rules_meta),
            dict(id=F.SOURCE_305, title="47 CFR 97.305", **rules_meta),
            dict(curated["source"]),
        ] + service_sources,
        "license_classes": [{"id": c, "label": CLASS_LABELS[c][0], "short": CLASS_LABELS[c][1]}
                            for c in F.CLASS_ORDER],
        "entries": bands + [e for e in service_entries if e["layer"] == "band"] + layers
                   + [e for e in service_entries if e["layer"] != "band"]
                   + [e for e in fcc_entries if e["band"] in shown],
    }
    if not errors:
        errors = [f"{code} {values}" for code, values in BP.validate(plan)]
    return plan, errors, skipped


# ── the rules snapshot ───────────────────────────────────────────────────────
def _sha256(data):
    return hashlib.sha256(data).hexdigest()


def _read_rules(directory, manifest_name, origin):
    with open(os.path.join(directory, manifest_name), encoding="utf-8") as fh:
        manifest = json.load(fh)
    texts = {}
    for section in SECTIONS:
        meta = manifest["sections"][section]
        with open(os.path.join(directory, meta["file"]), "rb") as fh:
            data = fh.read()
        if _sha256(data) != meta["sha256"]:
            raise ValueError(f"{os.path.join(directory, meta['file'])} does not match "
                             f"its {manifest_name}; refusing rules that were changed or torn")
        texts[section] = data.decode("utf-8")
    return Rules(texts["97.301"], texts["97.305"], manifest["as_of"],
                 manifest.get("fetched_at"), origin)


def read_snapshot(directory):
    """The committed rules. Raises if they are missing or do not match their hashes."""
    return _read_rules(directory, SNAPSHOT_MANIFEST, "snapshot")


def _atomic_bytes(path, data):
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path),
                               prefix="." + os.path.basename(path) + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_snapshot(directory, rules):
    """Write both sections, then their manifest last: a crash in between leaves
    hashes that do not match, which read_snapshot() refuses."""
    os.makedirs(directory, exist_ok=True)
    manifest = {"_comment": SNAPSHOT_COMMENT, "title": 47, "as_of": rules.as_of,
                "fetched_at": rules.fetched_at,
                "endpoint": "https://www.ecfr.gov/api/versioner/v1/full/{as_of}/"
                            "title-47.xml?part=97&section={section}", "sections": {}}
    for section, text in zip(SECTIONS, (rules.xml_301, rules.xml_305)):
        data = text.encode("utf-8")
        name = f"{section}.xml"
        _atomic_bytes(os.path.join(directory, name), data)
        manifest["sections"][section] = {"file": name, "bytes": len(data), "sha256": _sha256(data)}
    body = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
    _atomic_bytes(os.path.join(directory, SNAPSHOT_MANIFEST), body)
