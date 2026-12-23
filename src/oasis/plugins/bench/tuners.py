"""Which SDR the bench may open: an RTL-SDR that is plugged, or the Pluto when
present, assigned to no service. A held one is refused, never swapped for
another. The Pluto has no serial: it is keyed by its device id. Pure."""
from oasis.state import client

PLUTO = "pluto"


def _tuner(row, words=None):
    """The SDR as the bench shows it: an RTL-SDR's gain and ppm, and its FIR and volume
    only once they were set (FEED's own; never set, TUNE starts from the operator's last);
    the Pluto's gain, ppm and receive port. An RTL-SDR's tuner chip and its two USB words
    as read (identify, librtlsdr), never interpreted."""
    params = row.get("params") or {}
    if row.get("kind") == "pluto":
        return {"device": row["id"], "serial": PLUTO, "kind": "pluto", "model": None,
                "label": row.get("label"), "params": {k: params.get(k) for k in ("gain", "ppm", "rx")}}
    chosen = row.get("params_set")
    out = {k: params.get(k) for k in ("gain", "ppm", "fir", "vol")}
    if chosen is not None:
        out.update({k: None for k in ("fir", "vol") if k not in chosen})
    said = (words or {}).get(row.get("identity"))
    return {"device": row["id"], "serial": row.get("identity"), "kind": "rtl-sdr", "model": row.get("model"),
            "label": row.get("label"), "params": out, "tuner": row.get("tuner"), "words": list(said) if said else None}


def split(rows, plugged, words=None):
    """Sort the devices reply into free and held (with the services that hold them).
    words: {serial: (manufacturer, product)} as the dongles report them (sdr.usb_words)."""
    serials = {s for _i, s in plugged}
    out = {"free": [], "held": []}
    for r in rows:
        there = (r.get("kind") == "pluto" and r.get("present")) or (r.get("kind") == "rtl-sdr" and r.get("identity") in serials)
        if not there:
            continue
        services = sorted({s for svcs in (r.get("assignments") or {}).values() for s in svcs})
        if services:
            out["held"].append(dict(_tuner(r, words), services=services))
        else:
            out["free"].append(_tuner(r, words))
    for k in ("free", "held"):
        out[k].sort(key=lambda t: (t["kind"] == "pluto", t["serial"]))
    return out


def pick(split_result, serial=None):
    """The free SDR `serial` names (None = the first free one), or a Refused."""
    free = split_result["free"]
    if serial is None:
        if not free:
            raise client.Refused("bench.no_free")
        return free[0]
    for t in free:
        if t["serial"] == serial:
            return t
    for t in split_result["held"]:
        if t["serial"] == serial:
            raise client.Refused("bench.held", serial=serial, services=", ".join(t["services"]))
    raise client.Refused("bench.unknown_dongle", serial=serial)
