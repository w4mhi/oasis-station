"""The station's net log: check-ins, their sequence, and the net header.

The NET LOGGER panel keeps a copy in the browser's localStorage so a lost
network cannot cost a check-in; the station copy (state.db) is what survives a
cleared browser and is visible from every screen.

THE DOCUMENT IS THE PANEL'S OWN, key for key:

    {"rows": [{seq, utc, call, name, city, state, grid,
               rstS, rstR, lat, lon, traffic, notes, fcc}],
     "seq": <next sequence number>,
     "header": {nn, nf, nc, nd, nt, nm, nmAuto}}

The panel's CSV and ADIF exporters read this shape, so the store validates SHAPE
and never content: every field is the operator's, and a store that refused a
callsign that is not a callsign would lose a check-in mid-net over a typo.

WHOLE-DOCUMENT WRITES. Two browsers logging at once can lose a check-in (both
read, both append, the second write wins). One operator on one screen is the
real case; the fix when needed is an append endpoint for the check-in button.
"""
MAX_ROWS = 5000
MAX_TEXT = 500
ROW_TEXT = ("utc", "call", "name", "city", "state", "grid", "rstS", "rstR", "notes")
HEADER_TEXT = ("nn", "nf", "nc", "nd", "nt", "nm")


def blank():
    return {"rows": [], "seq": 1, "header": {}}


def _text(value):
    if value is None:
        return ""
    if not isinstance(value, str):
        value = str(value)
    return value.strip()[:MAX_TEXT]


def _coord(value):
    """A latitude or longitude, or None. Never 0.0 for a missing one: a check-in
    drawn at 0,0 is worse than one not drawn."""
    if value is None or value == "":
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if out == out and abs(out) != float("inf") else None


def _fcc(value):
    """Was the callsign found in the FCC index: True, False, or None (never asked).

    None is not False: a station that could not ask must not paint a row as
    "not in the database". (Old oasis's store dropped this field, so every row
    adopted from the station lost its mark.)"""
    return value if value is True or value is False else None


def _row(raw, seq_fallback):
    if not isinstance(raw, dict):
        return None
    row = {k: _text(raw.get(k)) for k in ROW_TEXT}
    try:
        row["seq"] = int(raw.get("seq"))
    except (TypeError, ValueError):
        row["seq"] = seq_fallback
    row["lat"] = _coord(raw.get("lat"))
    row["lon"] = _coord(raw.get("lon"))
    flag = raw.get("traffic")
    row["traffic"] = flag is True or flag == 1
    row["fcc"] = _fcc(raw.get("fcc"))
    return row


def normalise(doc):
    """The document as it will be stored. Unrecognised keys are dropped, never refused."""
    if not isinstance(doc, dict):
        return blank()
    rows = []
    raw_rows = doc.get("rows")
    if isinstance(raw_rows, list):
        for i, raw in enumerate(raw_rows[:MAX_ROWS]):
            row = _row(raw, i + 1)
            if row is not None:
                rows.append(row)
    header = {}
    raw_header = doc.get("header")
    if isinstance(raw_header, dict):
        header = {k: _text(raw_header.get(k)) for k in HEADER_TEXT}
        header["nmAuto"] = raw_header.get("nmAuto") is True
    try:
        seq = int(doc.get("seq"))
    except (TypeError, ValueError):
        seq = 0
    highest = max((r["seq"] for r in rows), default=0)
    return {"rows": rows, "seq": max(seq, highest + 1, 1), "header": header}
