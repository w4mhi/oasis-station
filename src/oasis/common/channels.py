"""The channels the station knows (configuration/core/channels.json): "aprs", the APRS
channels by region, for Setup's APRS frequency and BENCH's TUNE; "calling", the
FM calling frequency by country (SIGINT's start); "references",
the steady signals CALIBRATE measures against; "user", the points of interest
the antenna sweep marks. Codes and names are never translated."""
import json
from functools import lru_cache

from oasis.common import paths


@lru_cache(maxsize=1)
def _doc():
    with open(paths.config("core", "channels.json")) as f:
        return json.load(f)


def aprs():
    return _doc()["aprs"]


def ordered(country):
    """The APRS list with the entry covering `country` first."""
    mine = [c for c in aprs() if country in c["countries"]]
    return mine + [c for c in aprs() if c not in mine]


def region(country):
    """The code of the APRS entry covering `country` ("EU"), or None."""
    return next((c["code"] for c in aprs() if country in c["countries"]), None)


def calling_hz(country):
    """The FM calling frequency for `country`, in Hz: the first entry covering it."""
    for c in _doc()["calling"]:
        if c["countries"] == "*" or country in c["countries"]:
            return round(c["mhz"] * 1e6)
    return None


def setup_choices():
    """Setup's choices, in MHz: every frequency once, never a listen-only one."""
    out = []
    for c in aprs():
        if not c.get("listen_only") and c["mhz"] not in out:
            out.append(c["mhz"])
    return out


def listen_only_hz():
    return {round(c["mhz"] * 1e6) for c in aprs() if c.get("listen_only")}


def name(mhz):
    """'EU 144.800'; a frequency two regions share names both; one not listed is its MHz."""
    codes = [c["code"] for c in aprs() if c["mhz"] == mhz]
    return " · ".join(codes) + f" {mhz:.3f}" if codes else f"{mhz:.3f}"


def points(country, lo_hz, hi_hz):
    """The "user" points for `country` inside lo..hi, as sweep marks {hz, name, bw_hz}, by frequency."""
    out = []
    for p in _doc()["user"]:
        hz = round(p["mhz"] * 1e6)
        if (p["countries"] == "*" or country in p["countries"]) and lo_hz <= hz <= hi_hz:
            out.append({"hz": hz, "name": p["name"], "bw_hz": round(p["bw_khz"] * 1000)})
    return sorted(out, key=lambda m: m["hz"])


def references(country):
    """CALIBRATE's presets for `country`, by frequency: {name, hz, bw_hz}."""
    out = [{"name": r["name"], "hz": round(r["mhz"] * 1e6), "bw_hz": round(r["bw_khz"] * 1000)}
           for r in _doc().get("references", []) if r["countries"] == "*" or country in r["countries"]]
    return sorted(out, key=lambda r: r["hz"])
