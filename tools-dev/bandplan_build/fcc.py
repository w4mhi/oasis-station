"""tools-dev/bandplan_build/fcc.py — 47 CFR 97.301 and 97.305 as band plan entries.

PURE: text in, entries out. No network, no files, no clock. The builder fetches
the XML (or reads the committed snapshot) and hands it here, so every rule this
module applies is tested against the exact bytes the eCFR served.

WHAT THE eCFR XML LOOKS LIKE, and every trap in it is one this code handles:

  * One HTML-style <TABLE> per license paragraph of 97.301 -- (a) all classes,
    (b) Extra, (c) Advanced, (d) General, (e) Novice/Technician -- each preceded
    by a <P> that starts with the paragraph letter.
  * Columns: wavelength band, ITU Region 1, Region 2, Region 3, sharing notes.
    THE UNITED STATES IS REGION 2. Region 1 2 m is 144-146; ours is 144-148.
  * A row whose first cell is "VHF"/"HF"/... and whose next cells are "MHz" sets
    the UNIT for the rows below it. The unit rows have 4 or 5 cells.
  * "Do" (ditto) in the band column continues the band above: 1.25 m is
    219-220 AND 222-225, 13 cm is 2300-2310 AND 2390-2450. A band is a set of
    ranges, not a range.
  * "75 m" is the phone part of what everyone, including the legacy Band Plan
    page, calls 80 m. The band id folds it in; the FCC name is kept, because
    97.305's "Entire band" for 75 m means 3.600-4.000 and not all of 80 m.
  * "Above 275" has no upper edge and is reported, not invented.
  * 97.305 frequency cells are "Entire band", or a unit-suffixed list mixing
    single frequencies and ranges ("5.332, 5.348, 5.3515-5.3665, 5.373, 5.405 MHz").
  * One 97.305 cell drops a comma: "RTTY, data, test MCW, phone, SS, image".
    Modes are matched as words against a fixed vocabulary, so it still parses.

NOTHING IS DROPPED SILENTLY. Every row or item that cannot become an entry comes
back in `skipped` as a sentence, so a rule change that the parser does not
understand is visible in the build output instead of being a band that quietly
lost a segment.
"""
import re
import xml.etree.ElementTree as ET
from collections import namedtuple
from decimal import Decimal, InvalidOperation

Range = namedtuple("Range", "paragraph band fcc lo hi")
Emission = namedtuple("Emission", "cite band fcc lo hi modes")

CLASS_ORDER = ("technician", "general", "advanced", "extra")
# Novice licences are no longer issued; (e) is kept for the Technician half of
# it, and the plan's license_classes do not list Novice.
PARAGRAPH_CLASSES = {
    "a": CLASS_ORDER,
    "b": ("extra",),
    "c": ("advanced",),
    "d": ("general",),
    "e": ("technician",),
}
UNITS = {"kHz": Decimal(10) ** 3, "MHz": Decimal(10) ** 6, "GHz": Decimal(10) ** 9}
# The FCC's wavelength names that are not the band everyone means.
FCC_TO_BAND = {"75m": "80m"}
MODES_305 = ("MCW", "phone", "image", "RTTY", "data", "SS", "test", "pulse")
_MODE_BY_LOWER = {m.lower(): m for m in MODES_305}

# The two sections are ~31 KB and ~14 KB. A response forty times that is not
# the rule text, and expat is not handed it.
MAX_XML_BYTES = 2 * 1024 * 1024

_SPAN_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*[-–—]\s*(\d+(?:\.\d+)?)\s*$")
_SINGLE_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*$")
SOURCE_301 = "cfr-97.301"            # == band_plan.FCC_RULE_SOURCES
SOURCE_305 = "cfr-97.305"


def _text(el):
    return " ".join("".join(el.itertext()).split())


def fcc_key(label):
    """ "2 m" -> "2m", "1.25m" -> "1.25m", "70 cm" -> "70cm"."""
    return label.replace(" ", "").lower()


def band_id(key):
    return FCC_TO_BAND.get(key, key)


def _rows(xml_text):
    """(paragraph letter, [cell texts]) for every table row, in document order."""
    size = len(xml_text.encode("utf-8")) if isinstance(xml_text, str) else len(xml_text)
    if size > MAX_XML_BYTES:
        raise ValueError(f"the section is {size} bytes; the rule text is far smaller")
    root = ET.fromstring(xml_text)
    para = None
    for el in root.iter():
        if el.tag == "P":
            m = re.match(r"^\(([a-z])\)", _text(el))
            if m:
                para = m.group(1)
        elif el.tag == "TR":
            yield para, [_text(c) for c in el if c.tag in ("TD", "TH")]


def _hz(number, unit):
    """Exact Hz from a decimal string, or None. Decimal and not float: 5.3515 MHz
    through a float is 5351499.999..., and a band edge one Hz off is a segment
    that fails its containment check."""
    try:
        value = Decimal(number) * unit
    except (InvalidOperation, TypeError):
        return None
    if value != value.to_integral_value():
        return None
    return int(value)


def parse_97_301(xml_text, region=2):
    """Every privilege range in one ITU region column: (ranges, skipped)."""
    ranges, skipped = [], []
    unit, last_label, last_para = None, None, None
    for para, cells in _rows(xml_text):
        if para not in PARAGRAPH_CLASSES or not cells:
            continue
        if para != last_para:
            # A ditto never reaches across a paragraph.
            unit, last_label, last_para = None, None, para
        if cells[0].lower().startswith("wavelength band"):
            continue
        if len(cells) > 1 and cells[1] in UNITS:
            unit = UNITS[cells[1]]
            continue
        label = cells[0]
        if label in ("", "Do", "Do."):
            label = last_label
        else:
            last_label = label
        value = cells[region] if len(cells) > region else ""
        if not value:
            continue                        # not available in this region
        if label is None or unit is None:
            skipped.append(f"97.301({para}): row {cells!r} has no band or unit above it; not used")
            continue
        m = _SPAN_RE.match(value)
        lo = _hz(m.group(1), unit) if m else None
        hi = _hz(m.group(2), unit) if m else None
        if lo is None or hi is None or lo > hi:
            skipped.append(f"97.301({para}) {label}: {value!r} is not a closed range; not used")
            continue
        key = fcc_key(label)
        ranges.append(Range(para, band_id(key), key, lo, hi))
    return ranges, skipped


def _merge(spans):
    out = []
    for lo, hi in sorted(spans):
        if out and lo <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], hi))
        else:
            out.append((lo, hi))
    return out


def fcc_edges(ranges):
    """{fcc name: merged spans} over every licence class -- what 97.305 means by
    "Entire band"."""
    by = {}
    for r in ranges:
        by.setdefault(r.fcc, []).append((r.lo, r.hi))
    return {k: _merge(v) for k, v in by.items()}


def privileges(ranges):
    """Split each band where the set of licence classes changes.

    A sweep over every edge in the band: between two consecutive edges the
    classes are those of every range covering that stretch. Neighbours with the
    same classes merge, so 2 m is one segment and 40 m is four.

    A MERGED SEGMENT CITES EVERY PARAGRAPH BEHIND ANY PART OF IT. 23 cm reads
    "(a), (e)" across 1240-1300 although (e) covers only 1270-1295: (e) adds no
    class there, so the classes are exact and only the citation is broad.
    """
    by_band = {}
    for r in ranges:
        by_band.setdefault(r.band, []).append(r)
    out = []
    for band in sorted(by_band, key=lambda b: min(r.lo for r in by_band[b])):
        rs = by_band[band]
        edges = sorted({r.lo for r in rs} | {r.hi for r in rs})
        segs = []
        for x0, x1 in zip(edges, edges[1:]):
            covering = [r for r in rs if r.lo <= x0 and x1 <= r.hi]
            if not covering:
                continue
            classes = {c for r in covering for c in PARAGRAPH_CLASSES[r.paragraph]}
            ordered = [c for c in CLASS_ORDER if c in classes]
            paras = {r.paragraph for r in covering}
            if segs and segs[-1]["hi"] == x0 and segs[-1]["classes"] == ordered:
                segs[-1]["hi"] = x1
                segs[-1]["paragraphs"] = sorted(set(segs[-1]["paragraphs"]) | paras)
            else:
                segs.append({"band": band, "lo": x0, "hi": x1,
                             "classes": ordered, "paragraphs": sorted(paras)})
        out.extend(segs)
    return out


def _modes(text):
    found, unknown = [], []
    for word in re.findall(r"[A-Za-z]+", text):
        mode = _MODE_BY_LOWER.get(word.lower())
        if mode is None:
            unknown.append(word)
        elif mode not in found:
            found.append(mode)
    return found, unknown


def parse_97_305(xml_text, edges):
    """Emission types by frequency: (emissions, skipped). `edges` is
    fcc_edges() of 97.301, which resolves "Entire band" and bounds the rest."""
    emissions, skipped = [], []
    group = None
    for para, cells in _rows(xml_text):
        if not cells or cells[0].lower().startswith("wavelength band"):
            continue
        g = re.match(r"^\((\d+)\)\s*[A-Z]+:?$", cells[0])
        if g:
            group = g.group(1)
            continue
        row = re.match(r"^\(([ivxl]+)\)\s*(.+)$", cells[0])
        if not row or len(cells) < 3 or group is None:
            skipped.append(f"97.305: row {cells!r} is not a band row; not used")
            continue
        roman, label = row.groups()
        cite = f"97.305({para})({group})({roman})"
        key = fcc_key(label)
        modes, unknown = _modes(cells[2])
        if unknown:
            skipped.append(f"{cite} {label}: did not recognise {' '.join(unknown)!r} as an emission type")
        if not modes:
            skipped.append(f"{cite} {label}: no emission types recognised; not used")
            continue
        band_spans = edges.get(key, [])
        freq = cells[1]
        if freq.lower() == "entire band":
            if not band_spans:
                skipped.append(f"{cite} {label}: 'Entire band' but 97.301 has no {label}; not used")
            spans = [(lo, hi, label) for lo, hi in band_spans]
        else:
            spans = []
            unit_m = re.match(r"^(.*?)\s*(kHz|MHz|GHz)$", freq)
            items = unit_m.group(1).split(",") if unit_m else [freq]
            for item in items:
                item = item.strip()
                span = _SPAN_RE.match(item) if unit_m else None
                single = _SINGLE_RE.match(item) if unit_m else None
                unit = UNITS[unit_m.group(2)] if unit_m else None
                if span:
                    lo, hi = _hz(span.group(1), unit), _hz(span.group(2), unit)
                elif single:
                    lo = hi = _hz(single.group(1), unit)
                else:
                    lo = hi = None
                if lo is None or hi is None or lo > hi:
                    skipped.append(f"{cite} {label}: {item!r} is not a frequency or a closed range; not used")
                    continue
                spans.append((lo, hi, f"{item} {unit_m.group(2)}"))
        for lo, hi, shown in spans:
            if not any(blo <= lo and hi <= bhi for blo, bhi in band_spans):
                skipped.append(f"{cite} {label}: {shown} is outside the 97.301 edges of "
                               f"{label}; not used")
                continue
            emissions.append(Emission(cite, band_id(key), key, lo, hi, modes))
    return emissions, skipped


def to_entries(xml_301, xml_305, region=2):
    """Both sections as plan entries: (entries, edges by band id, skipped).

    The entries are the `privilege` and `emission` layers only. Band entries --
    labels, status, the page hints -- come from the curated amateur file, which
    the builder checks against the edges returned here.
    """
    ranges, skipped_301 = parse_97_301(xml_301, region=region)
    edges = fcc_edges(ranges)
    emissions, skipped_305 = parse_97_305(xml_305, edges)

    by_band = {}
    for key, spans in edges.items():
        by_band.setdefault(band_id(key), []).extend(spans)
    by_band = {b: _merge(s) for b, s in by_band.items()}

    entries = []
    for p in privileges(ranges):
        entries.append({
            "layer": "privilege", "band": p["band"], "lo": p["lo"], "hi": p["hi"],
            "classes": p["classes"], "source": SOURCE_301,
            "cite": "97.301(" + "), (".join(p["paragraphs"]) + ")",
        })
    for e in emissions:
        entries.append({
            "layer": "emission", "band": e.band, "lo": e.lo, "hi": e.hi,
            "modes": list(e.modes), "source": SOURCE_305, "cite": e.cite,
        })
    return entries, by_band, skipped_301 + skipped_305
