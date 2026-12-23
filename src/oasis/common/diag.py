"""DIAG's reading of a service: who holds it, in the reconciler's own order
(common/reconcile.py want(), then step()), and what it shows as evidence.
Pure: the facts come from oasis-state (the reconciler's), systemd and the
journal; nothing here asks anyone.

A gate answers yes, no, wait (nobody can tell) or skip (not asked of this
service). The first no or wait is the verdict, and the gates after it are off:
never reached.
"""
import difflib
import re

from oasis.common import reconcile, units

GATES = ("installed", "connected", "present", "operator", "safety", "with", "human", "units", "data")
GROUP = {"installed": "setup", "connected": "hardware", "present": "hardware", "operator": "operator",
         "safety": "system", "with": "system", "human": "system", "units": "service", "data": "service"}
# (gate, answer) -> (verdict, owner). Nothing to run is not a fault; a wait is the system's.
VERDICT = {
    ("installed", "no"): ("not_installed", "nothing"), ("installed", "wait"): ("busy", "system"),
    ("connected", "no"): ("no_device", "nothing"),
    ("present", "no"): ("absent", "nothing"), ("present", "wait"): ("presence_unknown", "system"),
    ("operator", "no"): ("stopped", "operator"),
    ("safety", "no"): ("safety", "system"),
    ("with", "no"): ("waiting", "system"), ("with", "wait"): ("units_unknown", "system"),
    ("human", "no"): ("paused", "system"),
    ("units", "no"): ("down", "service"), ("units", "wait"): ("units_unknown", "system"),
    ("data", "no"): ("silent", "service"),
}


# Core's own processes: systemd keeps them (or a path, a timer), never the reconciler.
CORE = [("web", units.SERVER), ("state", units.STATE), ("detect", units.DETECT), ("safety", units.SAFETY),
        ("installer", units.INSTALLER_PATH), ("refresh", units.REFRESH_TIMER)]
# A path's or a timer's work is logged by its service: read with the row, never judged.
CORE_JOURNAL = {"installer": [units.INSTALLER_SERVICE], "refresh": [units.REFRESH_SERVICE]}


def core_rows():
    """Core's processes as facts, beside the reconciler's."""
    return [{"key": f"core:{name}", "id": unit.rsplit(".", 1)[0], "core": True, "base": True,
             "installed": True, "units": [unit], "journal": CORE_JOURNAL.get(name, []), "chain_units": [], "files": {}}
            for name, unit in CORE]


def followed(rows, key, unit=None):
    """The units a journal may be followed for: the row's own, or the one named
    among them. None for a key or a unit that is not on the station."""
    names = next((r["units"] + (r.get("journal") or []) for r in rows if r["key"] == key), None)
    if not names or (unit and unit not in names):
        return None
    return [unit] if unit else list(names)


def actual(fact, states):
    """The state the reconciler judges by (Reconciler._actual): a service's
    first unit; every unit of a radio chain or of something kept running."""
    units = fact.get("units") or []
    if not units:
        return None
    if not fact.get("base") and not fact.get("chain"):
        return states.get(units[0])
    found = [states.get(u) for u in units]
    if any(s is None for s in found):
        return None
    return next((s for s in found if s not in reconcile.UP), found[0])


def _answers(fact, state):
    """{gate: yes / no / wait / skip}, each answered on its own."""
    base, auto = bool(fact.get("base")), bool(fact.get("automatic"))
    alone = base or auto or bool(fact.get("runs_alone")) or bool(fact.get("core"))
    out = {"installed": "wait" if fact.get("busy") else "yes" if fact.get("installed") else "no"}
    if auto:
        seen = [f.get("present") for f in fact.get("feeders") or []]
        out["connected"] = "skip"
        out["present"] = "yes" if True in seen else "wait" if None in seen else "no"
    elif alone:
        # It runs with or without one (Pat over telnet): a device shows, its absence holds nothing.
        out["connected"] = "yes" if fact.get("feeder") else "skip"
        out["present"] = "yes" if fact.get("feeder") and fact.get("present") is True else "skip"
    else:
        out["connected"] = "yes" if fact.get("feeder") else "no"
        out["present"] = {True: "yes", False: "no"}.get(fact.get("present"), "wait")
    stopped = not fact.get("running", True)
    by_safety = stopped and fact.get("stopped_by") == "safety"
    up = state in reconcile.UP
    if base or auto or fact.get("core"):
        out["operator"] = out["safety"] = "skip"
    else:
        out["operator"] = "no" if stopped and not by_safety else "yes"
        out["safety"] = "no" if by_safety or (fact.get("holds") and not up) else "yes"
    # with: the port needs another port's service running (Winlink on the IC-705: CAT).
    needs = fact.get("needs")
    out["with"] = "skip" if not needs else {True: "yes", False: "no"}.get(needs.get("up"), "wait")
    needs_human = (fact.get("transmits") is True and not fact.get("via") and not fact.get("unattended")
                   and not alone)
    out["human"] = "skip" if not needs_human else "yes" if fact.get("started") else "no"
    out["units"] = "wait" if state is None else "yes" if up else "no"
    out["data"] = "skip" if not fact.get("measures") else {True: "yes", False: "no"}.get(fact.get("flowing"), "wait")
    return out


def explain(fact, states):
    """{"gates": [[gate, answer]], "held": gate or None, "verdict", "owner"}.
    states: {unit: ActiveState or None}."""
    answers = _answers(fact, actual(fact, states))
    gates, held = [], None
    for gate in GATES:
        answer = answers[gate]
        if held is not None:
            answer = "off"
        elif answer in ("no", "wait") and (gate, answer) in VERDICT:
            held = gate
        gates.append([gate, answer])
    verdict, owner = VERDICT[(held, answers[held])] if held else ("running", "running")
    return {"gates": gates, "held": held, "verdict": verdict, "owner": owner}


# -- secrets ---------------------------------------------------------------------------

SECRET = re.compile(r"pass(word|wd)?|secret|token|api[_-]?key", re.I)
MASK = "•" * 8
_ASSIGN = re.compile(r"""^(\s*["']?[\w.-]*(?:pass(?:word|wd)?|secret|token|api[_-]?key)[\w.-]*["']?\s*[:=]\s*)(\S.*?)(,?\s*)$""", re.I)
_XML_BODY = re.compile(r"(<[^>/]*(?:pass|secret|token)[^>]*>)([^<]+)(</)", re.I)
_XML_ATTR = re.compile(r"""((?:pass\w*|secret|token)\s*=\s*)(["'])[^"']*\2""", re.I)


def mask_line(line):
    """One line of a config file with any password, secret or token hidden."""
    m = _ASSIGN.match(line)
    if m:
        return f"{m.group(1)}{MASK}{m.group(3)}"
    line = _XML_BODY.sub(lambda x: f"{x.group(1)}{MASK}{x.group(3)}", line)
    return _XML_ATTR.sub(lambda x: f"{x.group(1)}{x.group(2)}{MASK}{x.group(2)}", line)


def mask_value(key, value):
    """A setting's value, hidden when its key names a secret; dicts and lists all the way down."""
    if isinstance(value, dict):
        return {k: mask_value(k, v) for k, v in value.items()}
    if isinstance(value, list):
        return [mask_value(key, v) for v in value]
    if SECRET.search(str(key)) and value not in (None, "", False):
        return MASK
    return value


# -- the journal -----------------------------------------------------------------------

# Most daemons log everything at one priority: a line counts as an error by its words too.
WORDS = re.compile(r"\b(error|fail(ed|ure|s)?|fatal|cannot|can't|could not|couldn't|unable|refused|denied|"
                   r"no such|not found|busy|traceback|exception|pointless|timed? ?out|invalid)\b", re.I)


def journal_line(entry, units):
    """One journalctl -o json entry as {"t", "unit", "msg", "level", "pid1"}, or
    None when it is not about one of the units."""
    own = entry.get("_SYSTEMD_UNIT")
    unit = own if own in units else entry.get("UNIT") if entry.get("UNIT") in units else None
    if unit is None:
        return None
    msg = entry.get("MESSAGE")
    if isinstance(msg, list):                       # bytes that are not UTF-8: journalctl sends the numbers
        msg = bytes(b for b in msg if isinstance(b, int)).decode("utf-8", "replace")
    msg = mask_line(str(msg or ""))
    try:
        t = int(entry.get("__REALTIME_TIMESTAMP")) / 1e6
        prio = int(entry.get("PRIORITY", 6))
    except (TypeError, ValueError):
        return None
    level = "error" if prio <= 3 else "warning" if prio == 4 else "info"
    return {"t": t, "unit": unit, "msg": msg, "level": level, "pid1": own != unit,
            "suspect": level != "info" or bool(WORDS.search(msg))}


def since_start(lines, started):
    """The lines of each unit's last run: from when its main process last
    started (started: {unit: unix time or None}); a unit never started has none."""
    return [ln for ln in lines if started.get(ln["unit"]) is not None and ln["t"] >= started[ln["unit"]] - 1]


def first_error(lines, unit):
    """The index of the line to read first for a unit that is down: its own
    first suspect line, else systemd's about it; None when nothing stands out."""
    own = [i for i, ln in enumerate(lines) if ln["unit"] == unit and ln["suspect"]]
    return next((i for i in own if not lines[i]["pid1"]), own[0] if own else None)


# -- host files ------------------------------------------------------------------------

def against(here, wanted):
    """[[mark, line]]: the file as it is, read against what OASIS would write.
    "" on both sides; "-" here and not in what OASIS would write; "+" what
    OASIS would write that is not here. Masked: a password that differs is
    still marked."""
    old, new = here.splitlines(), wanted.splitlines()
    out = []
    for op, a0, a1, b0, b1 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if op == "equal":
            out += [["", mask_line(ln)] for ln in old[a0:a1]]
            continue
        out += [["-", mask_line(ln)] for ln in old[a0:a1]]
        out += [["+", mask_line(ln)] for ln in new[b0:b1]]
    return out


def differs(here, wanted):
    return here.splitlines() != wanted.splitlines()


def file_state(mtime, readable, started, unit_file=False, reload_needed=False):
    """missing / unreadable / changed / as_started / None (nothing to compare
    with). A unit file is changed when systemd says it must be read again."""
    if mtime is None:
        return "missing"
    if not readable:
        return "unreadable"
    if unit_file:
        return "changed" if reload_needed else "as_started"
    if started is None:
        return None
    return "changed" if mtime > started + 1 else "as_started"
