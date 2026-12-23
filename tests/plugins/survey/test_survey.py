"""SURVEY's record (plugins/survey/store.py) and its routes: what the station will and will not
append, and that every change is published for the other screens."""
import pytest

from oasis.common import db
from oasis.plugins.survey import routes, store
from oasis.server.app import create_app

H = {"X-OASIS-Request": "1"}
PLAN = {"travel": 5, "survey": 25, "report": None, "wait": 5}


@pytest.fixture
def conn(tmp_path):
    c = store.connect(tmp_path / "survey.db")
    yield c
    c.close()


def put(conn, sid, **body):
    return store.append(conn, sid, body)


def ready(conn):
    sid = store.current(conn)["id"]
    put(conn, sid, kind="obj", obj="Fire")
    put(conn, sid, kind="team", team="Team 1")
    put(conn, sid, kind="plan", plan=PLAN)
    return sid


def refused(code, conn, sid, **body):
    with pytest.raises(store.Refused) as exc:
        store.append(conn, sid, body)
    assert exc.value.code == f"survey.{code}"


def test_events_are_appended_in_order_with_the_station_time(conn):
    sid = store.current(conn)["id"]
    a = store.append(conn, sid, {"kind": "obj", "obj": " Fire "}, now=100.0)
    b = store.append(conn, sid, {"kind": "team", "team": "Team 1"}, now=101.0)
    assert a["obj"] == "Fire" and a["t"] == 100.0 and b["seq"] > a["seq"]
    assert [e["kind"] for e in store.events(conn, sid)] == ["obj", "team"]
    assert store.events(conn, sid, since=a["seq"]) == [b]
    assert store.last_seq(conn, sid) == b["seq"]


def test_names_are_checked_and_unique(conn):
    sid = store.current(conn)["id"]
    put(conn, sid, kind="obj", obj="Fire")
    refused("obj_exists", conn, sid, kind="obj", obj="Fire")
    refused("bad_obj", conn, sid, kind="obj", obj="  ")
    refused("bad_team", conn, sid, kind="team", team="x" * 61)
    refused("bad_kind", conn, sid, kind="drop_table")


def test_a_name_in_use_is_renamed_never_removed(conn):
    sid = ready(conn)
    put(conn, sid, kind="obj", obj="Spare")
    put(conn, sid, kind="remove", what="obj", name="Spare")
    put(conn, sid, kind="assign", team="Team 1", obj="Fire")
    refused("in_use", conn, sid, kind="remove", what="obj", name="Fire")
    put(conn, sid, kind="rename", what="obj", **{"from": "Fire", "to": "Fire station"})
    refused("unknown_obj", conn, sid, kind="rename", what="obj", **{"from": "Fire", "to": "X"})
    refused("unknown_obj", conn, sid, kind="assign", team="Team 1", obj="Spare")


def test_the_plan_needs_travel_and_a_survey_or_a_report(conn):
    sid = store.current(conn)["id"]
    refused("bad_plan", conn, sid, kind="plan", plan={"travel": None, "survey": 25})
    refused("plan_needs_survey_or_report", conn, sid, kind="plan", plan={"travel": 5})
    refused("bad_plan", conn, sid, kind="plan", plan={"travel": 5, "survey": 0})
    e = put(conn, sid, kind="plan", plan={"travel": 5, "report": 10})
    assert e["plan"] == {"travel": 5, "survey": None, "report": 10, "wait": None}


def test_startex_locks_the_plan_and_endex_ends_the_moves(conn):
    sid = store.current(conn)["id"]
    refused("not_ready", conn, sid, kind="startex")
    sid = ready(conn)
    put(conn, sid, kind="assign", team="Team 1", obj="Fire")
    refused("not_started", conn, sid, kind="left", team="Team 1")
    put(conn, sid, kind="startex")
    refused("started", conn, sid, kind="startex")
    refused("plan_locked", conn, sid, kind="plan", plan=PLAN)
    put(conn, sid, kind="left", team="Team 1")
    rep = put(conn, sid, kind="report", team="Team 1", col="b", note="we need water")
    refused("empty_note", conn, sid, kind="report", team="Team 1", col="r", note=" ")
    refused("bad_report", conn, sid, kind="report", team="Team 1", col="x", note="hm")
    put(conn, sid, kind="endex")
    refused("ended", conn, sid, kind="arrived", team="Team 1")
    # After ENDEX a report's colour can still be corrected; never a landmark's.
    put(conn, sid, kind="recolour", id=rep["seq"], col="r")
    refused("bad_report", conn, sid, kind="recolour", id=rep["seq"] - 1, col="r")


def test_an_objective_may_have_its_own_plan_until_startex(conn):
    sid = store.current(conn)["id"]
    put(conn, sid, kind="obj", obj="Medical")
    put(conn, sid, kind="team", team="Team 1")
    refused("not_ready", conn, sid, kind="startex")                 # no plan for Medical yet
    e = put(conn, sid, kind="objplan", obj="Medical", plan={"travel": 5, "survey": 90})
    assert e["plan"] == {"travel": 5, "survey": 90, "report": None, "wait": None}
    put(conn, sid, kind="mode", mode="survey")
    refused("bad_kind", conn, sid, kind="mode", mode="random")
    refused("unknown_obj", conn, sid, kind="objplan", obj="Fire", plan=None)
    refused("bad_kind", conn, sid, kind="teamplan", team="Team 1", plan=None)  # retired in 2.337
    put(conn, sid, kind="rename", what="obj", **{"from": "Medical", "to": "Medical/Triage"})
    put(conn, sid, kind="startex")                                  # every objective has a plan: no default needed
    refused("plan_locked", conn, sid, kind="objplan", obj="Medical/Triage", plan=None)
    refused("plan_locked", conn, sid, kind="mode", mode="rotation")


def test_a_report_may_carry_a_tally_and_only_a_tally_is_retallied(conn):
    sid = ready(conn)
    put(conn, sid, kind="assign", team="Team 1", obj="Fire")
    put(conn, sid, kind="startex")
    put(conn, sid, kind="left", team="Team 1")
    rep = put(conn, sid, kind="report", team="Team 1", col="r", note="", tally={"r": 3, "a": 2, "g": 5})
    assert rep["tally"] == {"r": 3, "a": 2, "g": 5, "k": 0} and rep["note"] == ""
    plain = put(conn, sid, kind="report", team="Team 1", col="a", note="one more", tally={"r": 0})
    assert "tally" not in plain                                      # all zero: a plain message
    refused("empty_note", conn, sid, kind="report", team="Team 1", col="b", note=" ", tally={"r": 0})
    refused("bad_tally", conn, sid, kind="report", team="Team 1", col="r", note="x", tally={"r": -1})
    refused("bad_tally", conn, sid, kind="report", team="Team 1", col="r", note="x", tally={"r": True})
    put(conn, sid, kind="retally", id=rep["seq"], tally={"r": 2, "a": 2, "g": 5, "k": 1})
    refused("bad_report", conn, sid, kind="retally", id=plain["seq"], tally={"r": 1})


def test_an_objective_colour_is_one_of_16_and_may_change_after_endex(conn):
    sid = ready(conn)
    assert put(conn, sid, kind="objcolour", obj="Fire", colour=3)["colour"] == 3
    refused("bad_kind", conn, sid, kind="objcolour", obj="Fire", colour=16)
    refused("bad_kind", conn, sid, kind="objcolour", obj="Fire", colour=True)
    refused("unknown_obj", conn, sid, kind="objcolour", obj="Nowhere", colour=1)
    put(conn, sid, kind="startex")
    put(conn, sid, kind="endex")
    assert put(conn, sid, kind="objcolour", obj="Fire", colour=None)["colour"] is None   # only a look


def test_a_new_survey_starts_empty_and_keeps_the_old(conn):
    sid = ready(conn)
    new = store.new_survey(conn)
    assert store.current(conn)["id"] == new["id"] != sid
    assert store.events(conn, new["id"]) == [] and len(store.events(conn, sid)) == 3


@pytest.fixture
def web(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    c = db.connect(tmp_path / "state.db")
    db.seed_station_defaults(c)
    db.record_installed(c, "survey", "2.0.0")
    c.close()
    published = []
    monkeypatch.setattr(routes.client, "publish", lambda topic, data, **kw: published.append((topic, data)))
    return create_app().test_client(), published


def test_the_routes_append_answer_and_publish(web):
    c, published = web
    d = c.get("/api/survey").get_json()
    assert d["ok"] and d["events"] == [] and d["seq"] == 0 and d["now"] > 0
    r = c.post("/api/survey/event", json={"kind": "obj", "obj": "Zone 1"}, headers=H).get_json()
    assert r["ok"] and r["event"]["obj"] == "Zone 1"
    assert published[-1] == ("survey.changed", {"survey": d["survey"]["id"], "seq": r["event"]["seq"]})
    r = c.post("/api/survey/event", json={"kind": "obj", "obj": "Zone 1"}, headers=H)
    assert r.status_code == 409 and r.get_json()["code"] == "survey.obj_exists"
    assert c.get(f"/api/survey?since={published[-1][1]['seq']}").get_json()["events"] == []
    new = c.post("/api/survey/new", headers=H).get_json()
    assert new["survey"]["id"] != d["survey"]["id"] and published[-1][0] == "survey.changed"
    assert c.get("/api/survey").get_json()["events"] == []


def test_a_template_keeps_the_setup_and_loads_as_a_new_survey(web, tmp_path):
    c, published = web
    body = {"name": "CERT drill", "mode": "rotation", "plan": PLAN, "teams": ["Team 1", {"name": "Team 2"}],
            "objectives": [{"name": "Fire", "plan": None}, {"name": "RIS", "plan": {"travel": 2, "report": 5}}, "Fire"]}
    r = c.post("/api/survey/templates", json=body, headers=H).get_json()
    assert r["ok"] and [o["name"] for o in r["template"]["objectives"]] == ["Fire", "RIS"] and r["template"]["file"] == "cert-drill"
    assert r["template"]["teams"] == ["Team 1", "Team 2"]
    listed = c.get("/api/survey/templates").get_json()["templates"]
    assert [(x["name"], x["objectives"], x["teams"]) for x in listed] == [("CERT drill", 2, 2)]
    first = c.get("/api/survey").get_json()["survey"]["id"]
    r = c.post("/api/survey/templates/load", json={"file": "cert-drill"}, headers=H).get_json()
    assert r["ok"] and r["survey"]["id"] != first and published[-1][0] == "survey.changed"
    evs = c.get("/api/survey").get_json()["events"]
    assert [e["kind"] for e in evs] == ["name", "mode", "obj", "obj", "team", "team", "plan", "objplan"]
    assert evs[0]["name"] == "CERT drill" and evs[-1] == {**evs[-1], "obj": "RIS", "plan": {"travel": 2, "survey": None, "report": 5, "wait": None}}


def test_a_template_is_checked(web):
    c, _ = web
    r = c.post("/api/survey/templates", json={"name": "", "objectives": ["Fire"]}, headers=H)
    assert r.status_code == 400 and r.get_json()["code"] == "survey.bad_template"
    r = c.post("/api/survey/templates", json={"name": "Empty"}, headers=H)
    assert r.get_json()["code"] == "survey.template_empty"
    r = c.post("/api/survey/templates", json={"name": "X", "objectives": ["Fire"], "plan": {"travel": 5}}, headers=H)
    assert r.get_json()["code"] == "survey.plan_needs_survey_or_report"
    r = c.post("/api/survey/templates/load", json={"file": "../../etc/passwd"}, headers=H)
    assert r.status_code == 404 and r.get_json()["code"] == "survey.no_template"
