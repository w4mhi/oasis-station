"""SURVEY's record: data/survey/survey.db, the plugin's own (like traffic.db).

Every press is an event, appended and never rewritten; the station stamps its time.
The board (teams, objectives, stages, times) is derived from the events by the page
(web/panel/model.js). A rename, a removal and a colour corrected are events too, so
the record keeps what was first said. A survey is a row; NEW SURVEY starts another,
the old one stays.

Checked here, so two screens cannot spoil the record: the kinds and their fields,
names known before they are used, one STARTEX and one ENDEX, the plan only before
STARTEX, a team's moves only between them. What is not applicable to a team's state
(LEFT twice from two screens) is ignored by the model.
"""
import json
import sqlite3
import time
from pathlib import Path

from oasis.common import paths, texts

NAME_MAX = 60
NOTE_MAX = 500
MINUTES_MAX = 600
COLOURS = ("r", "a", "g", "b")
TALLY = ("r", "a", "g", "k")                        # red, yellow, green, striped (deceased; never "black")
TALLY_MAX = 9999
# A team's moves, allowed only while the exercise runs.
MOVES = {"left", "arrived", "done", "clear", "contact"}
MODES = ("rotation", "survey")
# teamplan (2.334, a team's own times) is no longer taken: plans are the objectives' (2.337).
HUES = 16                                           # an objective's own colour: 0..15, red to blue
KINDS = {"name", "obj", "team", "rename", "remove", "plan", "objplan", "objcolour", "mode", "startex", "endex", "assign", "cancel",
         "report", "recolour", "retally"} | MOVES

SCHEMA = """
CREATE TABLE IF NOT EXISTS survey (id INTEGER PRIMARY KEY AUTOINCREMENT, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS event (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    survey INTEGER NOT NULL REFERENCES survey(id),
    t REAL NOT NULL,
    kind TEXT NOT NULL,
    data TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS event_survey ON event(survey, seq);
"""


class Refused(texts.CodedError):
    """An event the record will not take: code survey.<why>."""


def db_path():
    return paths.data_dir() / "survey" / "survey.db"


def connect(path=None):
    path = Path(path or db_path())
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=FULL")         # a press is on disk before it is answered
    conn.executescript(SCHEMA)
    return conn


def current(conn):
    """The survey being run: the newest, made the first time."""
    row = conn.execute("SELECT id, created FROM survey ORDER BY id DESC LIMIT 1").fetchone()
    if row:
        return dict(row)
    return new_survey(conn)


def new_survey(conn, now=None):
    with conn:
        cur = conn.execute("INSERT INTO survey (created) VALUES (?)", (now or time.time(),))
    return {"id": cur.lastrowid, "created": now or time.time()}


def events(conn, survey, since=0):
    rows = conn.execute("SELECT seq, t, kind, data FROM event WHERE survey = ? AND seq > ? ORDER BY seq",
                        (survey, since)).fetchall()
    return [{**json.loads(r["data"]), "seq": r["seq"], "t": r["t"], "kind": r["kind"]} for r in rows]


def last_seq(conn, survey):
    row = conn.execute("SELECT MAX(seq) FROM event WHERE survey = ?", (survey,)).fetchone()
    return row[0] or 0


def _name(value, what):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > NAME_MAX:
        if what == "obj":
            raise Refused("survey.bad_obj", max=NAME_MAX)
        if what == "template":
            raise Refused("survey.bad_template", max=NAME_MAX)
        raise Refused("survey.bad_team", max=NAME_MAX)
    return value.strip()


def _exists(what, name):
    if what == "obj":
        return Refused("survey.obj_exists", name=name)
    return Refused("survey.team_exists", name=name)


def _unknown(what, name):
    if what == "obj":
        return Refused("survey.unknown_obj", name=str(name))
    return Refused("survey.unknown_team", name=str(name))


def _minutes(value, required=False):
    if value in (None, "") and not required:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= MINUTES_MAX:
        raise Refused("survey.bad_plan", max=MINUTES_MAX)
    return value


def _tally(value):
    """{r, a, g, k} whole numbers 0..TALLY_MAX (missing ones 0), or None when not."""
    if not isinstance(value, dict):
        return None
    out = {}
    for c in TALLY:
        v = value.get(c, 0)
        if v in (None, ""):
            v = 0
        if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= TALLY_MAX:
            return None
        out[c] = v
    return out


def plan_of(body):
    """The plan as kept: TRAVEL required; SURVEY or REPORT EVERY; WAIT optional."""
    p = body.get("plan") if isinstance(body.get("plan"), dict) else {}
    plan = {"travel": _minutes(p.get("travel"), required=True), "survey": _minutes(p.get("survey")),
            "report": _minutes(p.get("report")), "wait": _minutes(p.get("wait"))}
    if not plan["survey"] and not plan["report"]:
        raise Refused("survey.plan_needs_survey_or_report")
    return plan


class _Facts:
    """What the checks need, from the events so far: names (after renames and removals),
    whether the exercise started or ended, and which events are reports."""

    def __init__(self, evs):
        self.objs, self.teams, self.reports, self.tallied = set(), set(), set(), set()
        self.planned, self.default = set(), False         # objectives with their own plan; a default
        self.started = self.ended = False
        for e in evs:
            k = e["kind"]
            if k == "obj":
                self.objs.add(e["obj"])
            elif k == "plan":
                self.default = True
            elif k == "objplan":
                (self.planned.add if e.get("plan") else self.planned.discard)(e["obj"])
            elif k == "team":
                self.teams.add(e["team"])
            elif k == "rename":
                names = self.objs if e["what"] == "obj" else self.teams
                names.discard(e["from"])
                names.add(e["to"])
                if e["what"] == "obj" and e["from"] in self.planned:
                    self.planned.discard(e["from"])
                    self.planned.add(e["to"])
            elif k == "remove":
                (self.objs if e["what"] == "obj" else self.teams).discard(e["name"])
            elif k == "startex":
                self.started = True
            elif k == "endex":
                self.ended = True
            elif k == "report":
                self.reports.add(e["seq"])
                if e.get("tally"):
                    self.tallied.add(e["seq"])

    def used(self, what, name, evs):
        return any(e.get(what) == name for e in evs if e["kind"] not in ("obj", "team", "rename", "remove", "objplan", "objcolour", "teamplan"))


def clean(body, evs):
    """The event to append, checked against the record so far; raises Refused."""
    kind = body.get("kind")
    if kind not in KINDS:
        raise Refused("survey.bad_kind")
    f = _Facts(evs)
    if f.ended and kind not in ("recolour", "rename", "name", "objcolour"):
        raise Refused("survey.ended")
    out = {}
    if kind == "name":
        out["name"] = body.get("name", "").strip()[:NAME_MAX] if isinstance(body.get("name"), str) else ""
    elif kind in ("obj", "team"):
        name = _name(body.get(kind), kind)
        if name in (f.objs if kind == "obj" else f.teams):
            raise _exists(kind, name)
        out[kind] = name
    elif kind in ("rename", "remove"):
        what = body.get("what")
        if what not in ("obj", "team"):
            raise Refused("survey.bad_kind")
        names = f.objs if what == "obj" else f.teams
        old = body.get("from" if kind == "rename" else "name")
        if old not in names:
            raise _unknown(what, old)
        if kind == "rename":
            new = _name(body.get("to"), what)
            if new in names:
                raise _exists(what, new)
            out.update({"what": what, "from": old, "to": new})
        else:
            if f.used(what, old, evs):
                raise Refused("survey.in_use", name=old)
            out.update({"what": what, "name": old})
    elif kind == "plan":
        if f.started:
            raise Refused("survey.plan_locked")
        out["plan"] = plan_of(body)
    elif kind == "objplan":                         # an objective's own times, or null: the default again
        if f.started:
            raise Refused("survey.plan_locked")
        obj = body.get("obj")
        if obj not in f.objs:
            raise _unknown("obj", obj)
        out.update({"obj": obj, "plan": None if body.get("plan") is None else plan_of(body)})
    elif kind == "objcolour":                       # the card's own colour, any time: only a look
        obj = body.get("obj")
        if obj not in f.objs:
            raise _unknown("obj", obj)
        colour = body.get("colour")
        if colour is not None and (isinstance(colour, bool) or not isinstance(colour, int) or not 0 <= colour < HUES):
            raise Refused("survey.bad_kind")
        out.update({"obj": obj, "colour": colour})
    elif kind == "mode":                            # ROTATION or SURVEY, until STARTEX
        if f.started:
            raise Refused("survey.plan_locked")
        if body.get("mode") not in MODES:
            raise Refused("survey.bad_kind")
        out["mode"] = body["mode"]
    elif kind == "startex":
        if f.started:
            raise Refused("survey.started")
        if not f.objs or not f.teams or not (f.default or f.objs <= f.planned):
            raise Refused("survey.not_ready")           # every objective needs a plan: its own or the default
    elif kind == "endex":
        if not f.started:
            raise Refused("survey.not_started")
    elif kind == "retally":                         # a tally corrected, never a plain message's
        seq = body.get("id")
        if seq not in f.tallied:
            raise Refused("survey.bad_report")
        tally = _tally(body.get("tally"))
        if tally is None:
            raise Refused("survey.bad_tally", max=TALLY_MAX)
        out.update({"id": seq, "tally": tally})
    elif kind == "recolour":
        seq = body.get("id")
        if seq not in f.reports or body.get("col") not in COLOURS:
            raise Refused("survey.bad_report")
        out.update({"id": seq, "col": body["col"]})
    else:                                           # assign, cancel, a move, a report: a team's
        team = body.get("team")
        if team not in f.teams:
            raise Refused("survey.unknown_team", name=str(team))
        out["team"] = team
        if kind in MOVES and not f.started:
            raise Refused("survey.not_started")
        if kind == "assign":
            if body.get("obj") not in f.objs:
                raise Refused("survey.unknown_obj", name=str(body.get("obj")))
            out["obj"] = body["obj"]
        if kind == "report":
            if body.get("col") not in COLOURS:
                raise Refused("survey.bad_report")
            note = body.get("note") if isinstance(body.get("note"), str) else ""
            tally = None
            if body.get("tally") is not None:            # casualties counted: numbers per triage colour
                tally = _tally(body["tally"])
                if tally is None:
                    raise Refused("survey.bad_tally", max=TALLY_MAX)
            if not note.strip() and not (tally and any(tally.values())):
                raise Refused("survey.empty_note")           # words, or numbers, or both
            out.update({"col": body["col"], "note": note.strip()[:NOTE_MAX]})
            if tally and any(tally.values()):
                out["tally"] = tally
    return kind, out


def append(conn, survey, body, now=None):
    """Check and append one event; return it as events() would."""
    with conn:                                      # one writer at a time: checked against what is there
        conn.execute("BEGIN IMMEDIATE")
        kind, data = clean(body, events(conn, survey))
        t = now or time.time()
        cur = conn.execute("INSERT INTO event (survey, t, kind, data) VALUES (?, ?, ?, ?)",
                           (survey, t, kind, json.dumps(data)))
    return {**data, "seq": cur.lastrowid, "t": t, "kind": kind}


# ---- templates: a survey's setup, kept by name (data/survey/templates/<slug>.json) --------
# The name, the objectives, the teams with their own plans, the default plan: never what
# happened. LOAD makes a new survey of it (the current one stays), through append(), so a
# template is checked as a press is.

TEMPLATES_MAX = 200


def templates_dir():
    return paths.data_dir() / "survey" / "templates"


def _slug(name):
    out = "".join(c.lower() if c.isalnum() else "-" for c in name).strip("-")
    return "-".join(p for p in out.split("-") if p)[:60] or "template"


def template_of(body):
    """The template to keep, checked; raises Refused."""
    name = _name(body.get("name"), "template")
    objs = body.get("objectives") if isinstance(body.get("objectives"), list) else []
    teams = body.get("teams") if isinstance(body.get("teams"), list) else []
    out = {"name": name, "mode": body.get("mode") if body.get("mode") in MODES else "rotation",
           "objectives": [], "teams": [], "plan": None}
    for o in objs:                                  # a name, or {name, plan} (2.337: plans are the objectives')
        o = o if isinstance(o, dict) else {"name": o}
        oname = _name(o.get("name"), "obj")
        if any(x["name"] == oname for x in out["objectives"]):
            continue
        colour = o.get("colour") if isinstance(o.get("colour"), int) and not isinstance(o.get("colour"), bool) and 0 <= o["colour"] < HUES else None
        out["objectives"].append({"name": oname, "plan": None if o.get("plan") is None else plan_of(o), "colour": colour})
    for tm in teams:                                # a name, or {name, ...} from before 2.337
        tname = _name(tm.get("name") if isinstance(tm, dict) else tm, "team")
        if tname not in out["teams"]:
            out["teams"].append(tname)
    if body.get("plan") is not None:
        out["plan"] = plan_of(body)
    if not out["objectives"] and not out["teams"]:
        raise Refused("survey.template_empty")
    return out


def save_template(body, now=None):
    tpl = {**template_of(body), "saved": now or time.time()}
    folder = templates_dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{_slug(tpl['name'])}.json"
    if not path.exists() and len(list(folder.glob("*.json"))) >= TEMPLATES_MAX:
        raise Refused("survey.templates_full", max=TEMPLATES_MAX)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(tpl, indent=2, ensure_ascii=False))
    tmp.replace(path)                               # a template is whole or not there
    return {"file": path.stem, **tpl}


def list_templates():
    out = []
    for path in sorted(templates_dir().glob("*.json")) if templates_dir().is_dir() else []:
        try:
            d = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        out.append({"file": path.stem, "name": d.get("name", path.stem), "saved": d.get("saved"),
                    "objectives": len(d.get("objectives", [])), "teams": len(d.get("teams", []))})
    return sorted(out, key=lambda x: str(x["name"]).lower())


def load_template(conn, file, now=None):
    """A new survey made of the template's setup; returns it. The current survey stays."""
    path = templates_dir() / f"{_slug(str(file))}.json"
    if not path.is_file():
        raise Refused("survey.no_template", name=str(file))
    tpl = template_of(json.loads(path.read_text()))
    cur = new_survey(conn, now)
    presses = [{"kind": "name", "name": tpl["name"]}, {"kind": "mode", "mode": tpl["mode"]}]
    presses += [{"kind": "obj", "obj": o["name"]} for o in tpl["objectives"]]
    presses += [{"kind": "team", "team": tm} for tm in tpl["teams"]]
    if tpl["plan"]:
        presses.append({"kind": "plan", "plan": tpl["plan"]})
    presses += [{"kind": "objplan", "obj": o["name"], "plan": o["plan"]} for o in tpl["objectives"] if o["plan"]]
    presses += [{"kind": "objcolour", "obj": o["name"], "colour": o["colour"]} for o in tpl["objectives"] if o.get("colour") is not None]
    for body in presses:
        append(conn, cur["id"], body, now)
    return cur
