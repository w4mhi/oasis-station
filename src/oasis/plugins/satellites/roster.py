"""The satellite roster: SatNOGS (who is alive, what each transmits) and
CelesTrak (the orbital elements) merged into the satellites this station can
use. Built by the install job (install.py) into data/satellites/roster.json;
read by the predictor and the page. Stdlib only.

What is carried (old oasis's rules, kept):
  - alive or in orbit, with a NORAD number and a TLE; never GEO (it does not pass);
  - active transmitters whose downlink an RTL-SDR can tune (24 MHz to 1.766 GHz);
  - at least one downlink this station can use: in 2 m, 70 cm, 23 cm or the
    137 MHz weather band, in a mode it can demodulate (FM family, CW, SSB) or
    plans to (LRPT, recorded now and decoded later). Telemetry it can never
    decode costs a pass computation forever and buys nothing.
  - labels from the transmitters (WEATHER ... CREWED), in LABELS order.
  - the operator's name for it, the amateur designator (AO-7), from SatNOGS'
    `names`: CelesTrak's names carry it for a quarter of the amateur group.
"""
import calendar
import json
import math
import os
import re
import tempfile
import time
import urllib.request

SAT_API = "https://db.satnogs.org/api/satellites/?format=json"
TX_API = "https://db.satnogs.org/api/transmitters/?format=json"
CELESTRAK = "https://celestrak.org/NORAD/elements/gp.php?{query}&FORMAT=tle"
GROUPS = ("amateur", "weather", "stations", "cubesat")
# The 137 MHz APT birds no bulk group lists: NOAA 15, 18, 19.
GAP_FILL = (25338, 28654, 33591)
USER_AGENT = "OASIS station (amateur radio; satellite pass prediction)"
TIMEOUT_S = 60

RTL_MIN_HZ, RTL_MAX_HZ = 24_000_000, 1_766_000_000
AMATEUR_BANDS_MHZ = ((144.0, 148.0), (420.0, 450.0), (1240.0, 1300.0))
WX_BAND_MHZ = (137.0, 138.0)
USABLE_BANDS_MHZ = AMATEUR_BANDS_MHZ + (WX_BAND_MHZ,)
LIVE = ("alive", "in orbit")

LABELS = ("WEATHER", "VOICE", "FM", "APRS", "SSTV", "LINEAR", "SSB", "DATA", "CREWED")
MODE_LABELS = {
    "APT": ("WEATHER",), "LRPT": ("WEATHER",),
    "FM": ("VOICE", "FM"), "FMN": ("VOICE", "FM"), "NFM": ("VOICE", "FM"),
    "SSTV": ("SSTV",), "SSB": ("LINEAR", "SSB"),
    "BPSK": ("DATA",), "GMSK": ("DATA",), "AFSK": ("DATA",), "FSK": ("DATA",), "GFSK": ("DATA",), "MSK": ("DATA",),
}
WORKABLE = frozenset(("VOICE", "FM", "SSTV", "LINEAR", "SSB"))   # stripped from a downlink proven out of band
FM_FAMILY = ("FM", "NFM", "FMN", "AFSK", "FSK", "GFSK", "GMSK", "MSK", "SSTV", "APT", "APRS")
PLANNED = ("LRPT",)
CREWED = (25544,)

MU_KM3_S2, EARTH_R_KM = 398600.4418, 6378.137
DESIGNATOR = re.compile(r"\b([A-Z]O-\d{1,3}|RS-\d{1,3})(?![0-9-])")


# -- the elements --------------------------------------------------------------------

def parse_tles(text):
    """{norad: (name, line1, line2)} from 3-line TLE text; anything else skipped."""
    lines = [ln.rstrip() for ln in (text or "").splitlines() if ln.strip()]
    out, i = {}, 0
    while i + 2 < len(lines):
        name, l1, l2 = lines[i], lines[i + 1], lines[i + 2]
        if l1.startswith("1 ") and l2.startswith("2 ") and len(l1) >= 69 and len(l2) >= 69:
            try:
                out[int(l1[2:7])] = (name.strip(), l1, l2)
            except ValueError:
                pass
            i += 3
        else:
            i += 1
    return out


def epoch(line1):
    """The elements' epoch, epoch seconds (UTC), from line 1."""
    yy, day = int(line1[18:20]), float(line1[20:32])
    year = 2000 + yy if yy < 57 else 1900 + yy
    return calendar.timegm((year, 1, 1, 0, 0, 0)) + (day - 1) * 86400.0


def newest_epoch(doc):
    epochs = [epoch(s["l1"]) for s in (doc or {}).get("satellites", []) if s.get("l1")]
    return max(epochs) if epochs else None


def orbit_class(line2):
    """LEO, MEO, HEO or GEO from line 2 (eccentricity, mean motion), or None."""
    try:
        ecc = float("0." + line2[26:33].strip())
        rev_day = float(line2[52:63])
    except (ValueError, IndexError, TypeError):
        return None
    if rev_day <= 0:
        return None
    n = rev_day * 2 * math.pi / 86400.0
    a = (MU_KM3_S2 / (n * n)) ** (1 / 3)
    if ecc >= 0.25:
        return "HEO"
    if a * (1 - ecc) - EARTH_R_KM >= 35000:
        return "GEO"
    return "LEO" if a * (1 + ecc) - EARTH_R_KM < 2000 else "MEO"


# -- SatNOGS -------------------------------------------------------------------------

def designator(name, names):
    """The amateur designator (AO-7) in SatNOGS' free-text `names`, or None
    when there is none or the name already is it."""
    m = DESIGNATOR.search((names or "").upper())
    if not m or m.group(1) in (name or "").upper():
        return None
    return m.group(1)


def parse_satellites(raw):
    out = {}
    for s in raw or []:
        norad = s.get("norad_cat_id")
        if norad is None or (s.get("status") or "").lower() not in LIVE:
            continue
        name = s.get("name") or str(norad)
        out[int(norad)] = {"name": name, "status": s.get("status"), "designator": designator(name, s.get("names"))}
    return out


def _mhz(hz):
    return round(hz / 1e6, 6) if hz else None


def parse_transmitters(raw):
    """{norad: [transmitter]}: active, with a downlink an RTL-SDR tunes."""
    out = {}
    for t in raw or []:
        low = t.get("downlink_low")
        if (t.get("status") or "").lower() != "active" or t.get("norad_cat_id") is None:
            continue
        if not low or not RTL_MIN_HZ <= low <= RTL_MAX_HZ:
            continue
        out.setdefault(int(t["norad_cat_id"]), []).append({
            "mode": t.get("mode"), "type": t.get("type"), "description": t.get("description"),
            "down_mhz": _mhz(low), "up_mhz": _mhz(t.get("uplink_low"))})
    return out


def _tokens(mode):
    return [tok for tok in re.split(r"[^A-Z0-9]+", (mode or "").upper()) if tok]


def _in(freq, bands):
    return freq is not None and any(lo <= freq <= hi for lo, hi in bands)


def demodulable(mode):
    toks = _tokens(mode)
    return any(t.startswith(p) for t in toks for p in ("CW", "LSB", "USB", "SSB") + FM_FAMILY)


def planned(mode):
    return any(t.startswith(p) for t in _tokens(mode) for p in PLANNED)


def _labels_of(t):
    tags = set()
    for tok in _tokens(t.get("mode")):
        tags.update(MODE_LABELS.get(tok, ()))
    if t.get("down_mhz") is not None and not _in(t["down_mhz"], AMATEUR_BANDS_MHZ):
        tags -= WORKABLE                     # proven out of band: not workable here
    desc = (t.get("description") or "").upper()
    tags.update(lab for lab in ("APRS", "SSTV") if lab in desc)
    if _in(t.get("down_mhz"), (WX_BAND_MHZ,)):
        tags.add("WEATHER")
    if t.get("type") == "Transponder":
        tags.update(("LINEAR", "SSB"))
    if "APRS" in tags:
        tags.discard("DATA")
    return tags


def labels_for(transmitters, norad):
    tags = set()
    for t in transmitters:
        tags |= _labels_of(t)
    if norad in CREWED:
        tags.add("CREWED")
    return [lab for lab in LABELS if lab in tags]


def downlinks(transmitters):
    """The downlinks this station can use, one per (mode, frequency): SatNOGS
    lists one radio's configurations as several transmitters. A duplicate's
    uplink is adopted when the one kept has none (their order means nothing)."""
    out, seen = [], {}
    for t in transmitters:
        if not _in(t.get("down_mhz"), USABLE_BANDS_MHZ):
            continue
        key = ((t.get("mode") or "").strip().upper(), t["down_mhz"])
        if key in seen:
            if seen[key]["uplink_mhz"] is None and t.get("up_mhz"):
                seen[key]["uplink_mhz"] = t["up_mhz"]
            continue
        seen[key] = {"mode": t.get("mode") or "", "freq_mhz": t["down_mhz"], "uplink_mhz": t.get("up_mhz")}
        out.append(seen[key])
    return out


# -- the roster ----------------------------------------------------------------------

def build(sats_raw, txs_raw, tle_text, built_at=None):
    """The roster document from SatNOGS' two lists and CelesTrak's TLE text."""
    sats, txs, tles = parse_satellites(sats_raw), parse_transmitters(txs_raw), parse_tles(tle_text)
    out = []
    for norad in sorted(sats):
        transmitters = txs.get(norad)
        if not transmitters or norad not in tles:
            continue
        labels = labels_for(transmitters, norad)
        orbit = orbit_class(tles[norad][2])
        usable = downlinks(transmitters)
        if not labels or orbit == "GEO" or not any(demodulable(d["mode"]) or planned(d["mode"]) for d in usable):
            continue
        meta = sats[norad]
        out.append({"norad": norad, "name": meta["name"], "designator": meta["designator"], "orbit": orbit,
                    "status": meta["status"], "labels": labels, "downlinks": usable,
                    "l1": tles[norad][1], "l2": tles[norad][2]})
    return {"built_at": built_at or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "source": "SatNOGS DB + CelesTrak", "count": len(out), "satellites": out}


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
        return r.read().decode("utf-8", "replace")


def fetch(log=print):
    """Download both sources and build the roster (online)."""
    log(f"SatNOGS: {SAT_API}")
    sats = json.loads(_get(SAT_API))
    log(f"SatNOGS: {TX_API}")
    txs = json.loads(_get(TX_API))
    texts = []
    for group in GROUPS:
        log(f"CelesTrak: {group}")
        texts.append(_get(CELESTRAK.format(query=f"GROUP={group}")))
    for norad in GAP_FILL:
        texts.append(_get(CELESTRAK.format(query=f"CATNR={norad}")))
    return build(sats, txs, "\n".join(texts))


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) and isinstance(doc.get("satellites"), list) else None


def save(doc, path):
    path = os.fspath(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".roster.")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(doc, f, separators=(",", ":"))
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)
