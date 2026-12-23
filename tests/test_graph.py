"""The feature graph (common/graph.py) and what Setup and the worker do with
it: a need names a feature, a capability or a country; the order of any list
is never a rule; several providers are the operator's choice."""
import itertools
import sys

import pytest

from oasis.common import db, features, graph, jobs
from oasis.server import api_setup
from oasis.server.app import create_app

H = {"X-OASIS-Request": "1"}


def _m(fid, needs=(), caps=(), kind="radio"):
    return {"id": fid, "kind": kind, "group": "services", "countries": "*", "install": "x:y", "remove": "x:y",
            "needs": list(needs), "capabilities": list(caps)}


# His example (2026-10-05): A needs X, B needs Y, C needs X and Y, G needs B.
ABC = {"X": [], "Y": [], "A": ["X"], "B": ["Y"], "C": ["X", "Y"], "G": ["B"]}
# The shipped shape: RADIO needs radio, radio needs an SDR, two features provide one.
SDR = {"rtl": _m("rtl", caps=["sdr"]), "pluto": _m("pluto", caps=["sdr", "pluto"]), "radio": _m("radio", ["sdr"]),
       "rx": _m("rx", ["radio"]), "bus": _m("bus"), "nwr": _m("nwr", ["radio", "bus", "country:us"]),
       "us": _m("us", kind="country")}


def _valid(order, graph_):
    seen = set()
    for f in order:
        if not all(r in seen for r in graph_[f]):
            return False
        seen.add(f)
    return True


def test_no_declaration_order_is_a_rule():
    for perm in itertools.permutations(ABC):
        for flip in (False, True):
            ms = {f: _m(f, reversed(ABC[f]) if flip else ABC[f]) for f in perm}
            for target in ABC:
                assert _valid(graph.plan_install(target, ms=ms)["order"], ABC), (perm, target)


def test_his_example():
    ms = {f: _m(f, ABC[f]) for f in "CABGXY"}
    assert graph.plan_install("G", ms=ms)["order"] == ["Y", "B", "G"]
    assert graph.plan_install("G", have={"Y"}, ms=ms)["order"] == ["B", "G"]
    assert graph.dependents("Y", {"A", "B", "C", "G", "X", "Y"}, ms) == ["B", "C"]


def test_a_capability_with_two_providers_is_a_choice_never_a_guess():
    plan = graph.plan_install("rx", ms=SDR)
    assert plan["choose"] == [{"need": "sdr", "for": "radio", "providers": ["pluto", "rtl"]}]
    assert graph.plan_install("rx", choices={"sdr": "pluto"}, ms=SDR)["order"] == ["pluto", "radio", "rx"]
    assert graph.plan_install("rx", have={"rtl"}, ms=SDR) == {"order": ["radio", "rx"], "choose": []}


def test_a_country_need_is_its_pack():
    assert graph.providers("country:us", SDR) == ["us"]
    assert graph.plan_install("nwr", have={"rtl"}, ms=SDR)["order"] == ["radio", "bus", "us", "nwr"]


def test_removal_is_refused_only_while_nothing_else_provides():
    assert graph.dependents("rtl", {"rtl", "radio", "rx"}, SDR) == ["radio"]
    assert graph.dependents("rtl", {"rtl", "pluto", "radio", "rx"}, SDR) == []     # the Pluto still provides an SDR


def test_removal_cascades_only_through_what_was_pulled_and_nothing_else_needs():
    have = {"rtl", "radio", "rx", "bus", "us", "nwr"}
    # nwr pulled bus and us; radio and rtl were pulled for rx, which stays.
    assert graph.plan_remove("nwr", have, pulled={"bus", "us", "radio", "rtl"}, ms=SDR) == \
        {"remove": ["nwr", "bus", "us"], "refused_by": []}
    # rx goes too: now radio and rtl are no one's.
    assert graph.plan_remove("rx", have - {"nwr", "bus", "us"}, pulled={"radio", "rtl"}, ms=SDR)["remove"] == \
        ["rx", "radio", "rtl"]
    # His rule: one the operator chose is never taken with it.
    assert graph.plan_remove("rx", {"rtl", "radio", "rx"}, pulled={"radio"}, ms=SDR)["remove"] == ["rx", "radio"]
    assert graph.plan_remove("radio", {"rtl", "radio", "rx"}, ms=SDR) == {"remove": [], "refused_by": ["rx"]}


def test_a_loop_and_a_need_nothing_provides_are_found():
    ms = {"a": _m("a", ["b"]), "b": _m("b", ["a"]), "c": _m("c", ["nothing"])}
    assert graph.problems(ms) == ["a: needs loop back to itself", "b: needs loop back to itself",
                                  "c: nothing provides 'nothing'"]
    with pytest.raises(ValueError, match="loop"):
        graph.plan_install("a", ms=ms)


def test_the_shipped_graph_has_no_problem():
    assert graph.problems() == []


# -- Setup and the worker --------------------------------------------------------------

@pytest.fixture
def fake(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(features, "manifests", lambda: SDR)
    monkeypatch.setattr(sys, "platform", "linux")
    conn = db.connect(tmp_path / "state.db")
    db.seed_station_defaults(conn)
    db.set_station_settings(conn, {"callsign": "N0CALL", "grid": "FN31"})     # a station that says who and where
    yield conn
    conn.close()


def test_nothing_installs_before_the_station_has_a_callsign_and_grid(fake):
    # .28, 2026-10-24: features installed before the grid; SATELLITES then had no position.
    db.set_station_settings(fake, {"callsign": "", "grid": ""})
    c = create_app().test_client()
    shown = c.post("/api/setup/queue", json={"install": ["rtl"], "remove": []}, headers=H).get_json()
    assert shown["unnamed"] is True
    r = c.post("/api/setup/queue/run", json={"install": ["rtl"], "remove": []}, headers=H)
    assert r.status_code == 409 and r.get_json()["code"] == "setup.no_station" and jobs.pending() == []
    db.set_station_settings(fake, {"callsign": "N0CALL", "grid": "FN31"})
    assert c.post("/api/setup/queue", json={"install": ["rtl"], "remove": []}, headers=H).get_json()["unnamed"] is False


def _queued():
    return [j["payload"]["feature"] for j in jobs.pending("install_feature")]


def test_setup_asks_which_sdr_then_queues_in_order(fake):
    c = create_app().test_client()
    r = c.post("/api/setup/features", json={"feature": "rx", "selected": True}, headers=H)
    assert r.status_code == 409 and r.get_json()["code"] == "setup.choose" and _queued() == []
    body = c.post("/api/setup/features", json={"feature": "rx", "selected": True, "choices": {"sdr": "rtl"}},
                  headers=H).get_json()
    assert _queued() == ["rtl", "radio", "rx"] and body["job"] == body["jobs"][-1]


def test_one_still_needed_is_not_removed(fake):
    for f in ("rtl", "radio"):
        db.record_installed(fake, f, "2.0.0")
    r = create_app().test_client().post("/api/setup/features", json={"feature": "rtl", "selected": False}, headers=H)
    assert r.status_code == 409 and r.get_json()["code"] == "setup.still_required"


def test_the_worker_refuses_an_install_whose_need_failed(fake):
    jobs.submit("install_feature", {"feature": "rtl"})
    jobs.submit("install_feature", {"feature": "radio"})

    def install(p, log):
        if p["feature"] == "rtl":
            return [{"name": "apt", "ok": False, "error": "apt"}]
        return features.install_job(p, log)
    results = jobs.run_pending({"install_feature": install})
    assert results[1]["ok"] is False and "radio needs sdr" in results[1]["error"]


def test_the_worker_counts_a_need_installed_just_before(fake, monkeypatch):
    monkeypatch.setattr(features, "_job", lambda action, p, log: [{"name": "installed " + p["feature"]}])
    jobs.submit("install_feature", {"feature": "pluto"})
    jobs.submit("install_feature", {"feature": "radio"})
    assert [r["ok"] for r in jobs.run_pending({"install_feature": features.install_job})] == [True, True]


def test_a_station_missing_a_need_gets_it_only_when_there_is_no_choice(fake):
    db.record_installed(fake, "nwr", "2.0.0")
    db.record_installed(fake, "radio", "2.0.0")
    api_setup.install_requirements(fake)
    assert _queued() == ["bus", "us"]                   # radio's SDR is a choice: left to the operator
    assert api_setup.install_requirements(fake) == []   # once


def test_job_ids_sort_in_the_order_they_were_queued(fake):
    ids = [jobs.submit("install_feature", {"feature": str(i)}) for i in range(20)]
    assert ids == sorted(ids)


def test_the_plan_says_what_a_change_does_before_it_runs(fake):
    c = create_app().test_client()
    p = c.post("/api/setup/plan", json={"feature": "rx", "selected": True}, headers=H).get_json()
    assert [x["id"] for x in p["choose"][0]["providers"]] == ["pluto", "rtl"] and _queued() == []
    p = c.post("/api/setup/plan", json={"feature": "rx", "selected": True, "choices": {"sdr": "rtl"}},
               headers=H).get_json()
    assert [x["id"] for x in p["install"]] == ["rtl", "radio", "rx"] and p["choose"] == [] and _queued() == []


def test_what_was_pulled_is_remembered_and_goes_with_what_pulled_it(fake):
    c = create_app().test_client()
    c.post("/api/setup/features", json={"feature": "rx", "selected": True, "choices": {"sdr": "rtl"}}, headers=H)
    assert db.pulled_features(fake) == {"rtl", "radio"}
    for f in ("rtl", "radio", "rx"):
        db.record_installed(fake, f, "2.0.0")
    p = c.post("/api/setup/plan", json={"feature": "rx", "selected": False}, headers=H).get_json()
    assert [x["id"] for x in p["remove"]] == ["rx", "radio", "rtl"]
    db.select_feature(fake, "rtl", True)                 # now the operator chooses it: never taken with rx
    assert db.pulled_features(fake) == {"radio"}
    db.select_feature(fake, "rtl", True, pulled=True)    # pulled again by something: still chosen
    assert db.pulled_features(fake) == {"radio"}


# -- Setup's queue: the switches as one plan ----------------------------------------------

def test_the_queue_installs_what_is_needed_first_and_says_why():
    p = graph.plan_queue(["nwr"], [], have={"us"}, choices={"sdr": "rtl"}, ms=SDR)
    assert p["install"] == ["rtl", "radio", "bus", "nwr"] and p["remove"] == []
    assert p["why"] == {"rtl": {"for": "nwr"}, "radio": {"for": "nwr"}, "bus": {"for": "nwr"}}
    # Two switched on that share a need: it is installed once, before both.
    p = graph.plan_queue(["rx", "nwr"], [], have={"us", "rtl"}, ms=SDR)
    assert p["install"] == ["radio", "rx", "bus", "nwr"]


def test_the_queue_asks_which_provider_and_never_guesses():
    p = graph.plan_queue(["rx"], [], have=set(), ms=SDR)
    assert p["choose"] == [{"need": "sdr", "for": "radio", "providers": ["pluto", "rtl"]}] and p["install"] == ["radio", "rx"]


def test_a_ticked_provider_answers_the_need_whatever_the_list_order():
    # The SDRs ticked after what needs them: no question, and they install first.
    for order in (["nwr", "rx", "pluto", "rtl"], ["pluto", "rtl", "nwr", "rx"]):
        p = graph.plan_queue(order, [], have={"us"}, ms=SDR)
        assert p["choose"] == [], order
        assert p["install"].index("pluto") < p["install"].index("radio") and "rtl" in p["install"], order
    # One ticked of two: that one, never a question.
    p = graph.plan_queue(["rx", "rtl"], [], have=set(), ms=SDR)
    assert p["choose"] == [] and p["install"] == ["rtl", "radio", "rx"]


def test_the_queue_asks_once_per_need():
    ms = {**SDR, "bench": _m("bench", ["sdr"])}
    p = graph.plan_queue(["rx", "bench"], [], have=set(), ms=ms)
    assert p["choose"] == [{"need": "sdr", "for": "radio", "providers": ["pluto", "rtl"]}]


def test_the_queue_removes_first_in_an_order_that_works_and_takes_what_was_pulled():
    have = {"rtl", "radio", "rx"}
    # radio first in the list: refused alone, it goes once rx is gone.
    p = graph.plan_queue([], ["radio", "rx"], have=have, pulled={"rtl"}, ms=SDR)
    assert p["remove"] == ["rx", "radio", "rtl"] and p["refused"] == []
    assert p["why"] == {"rtl": {"unneeded": True}}


def test_the_queue_refuses_a_removal_something_kept_still_needs():
    p = graph.plan_queue([], ["radio"], have={"rtl", "radio", "rx"}, ms=SDR)
    assert p["remove"] == [] and p["refused"] == [{"feature": "radio", "by": ["rx"]}]


def test_the_queue_endpoint_shows_then_runs_removals_before_installs(fake):
    for f in ("rtl", "radio", "rx", "us"):
        db.record_installed(fake, f, "2.0.0")
    c = create_app().test_client()
    body = {"install": ["nwr"], "remove": ["rx"]}
    p = c.post("/api/setup/queue", json=body, headers=H).get_json()
    assert [i["id"] for i in p["remove"]] == ["rx"] and [i["id"] for i in p["install"]] == ["bus", "nwr"]
    assert p["install"][0]["why"] and p["install"][1]["why"] is None and _queued() == []
    out = c.post("/api/setup/queue/run", json=body, headers=H).get_json()
    assert [(j["action"], j["feature"]) for j in out["jobs"]] == [("remove", "rx"), ("install", "bus"), ("install", "nwr")]
    assert [j["payload"]["feature"] for j in jobs.pending()] == ["rx", "bus", "nwr"]
    assert db.pulled_features(fake) >= {"bus"} and "nwr" not in db.pulled_features(fake)


def test_the_queue_does_not_run_with_a_choice_or_a_refusal_open(fake):
    c = create_app().test_client()
    r = c.post("/api/setup/queue/run", json={"install": ["rx"], "remove": []}, headers=H)
    assert r.status_code == 409 and r.get_json()["code"] == "setup.choose" and jobs.pending() == []
    assert c.post("/api/setup/queue", json={"install": "rx"}, headers=H).status_code == 400


def test_the_queue_leaves_out_an_install_beside_what_it_conflicts_with():
    ms = {"a": _m("a"), "b": {**_m("b"), "conflicts": ["a"]}, "c": _m("c", ["b"])}
    assert graph.conflicts("a", ms) == {"b"} and graph.conflicts("b", ms) == {"a"}      # read both ways
    p = graph.plan_queue(["c"], [], have={"a"}, ms=ms)                                    # c pulls b, b clashes with a
    assert p["install"] == [] and p["conflicts"] == [{"feature": "c", "with": ["a"]}]
    p = graph.plan_queue(["a", "b"], [], have=set(), ms=ms)                               # both at once: the second is left out
    assert p["install"] == ["a"] and p["conflicts"] == [{"feature": "b", "with": ["a"]}]
    p = graph.plan_queue(["b"], ["a"], have={"a"}, ms=ms)                                 # swapping: the removal comes first
    assert p["remove"] == ["a"] and p["install"] == ["b"] and p["conflicts"] == []


def test_the_shipped_conflicts_are_declared_both_ways():
    ms = features.manifests()
    for fid, m in ms.items():
        for other in m.get("conflicts", []):
            assert other in ms and fid in ms[other].get("conflicts", []), (fid, other)
    assert graph.conflicts("draws") == {"drapi", "l76x", "ep0152"}


# -- options: finer nodes (APRS's FEED) ---------------------------------------------------

def test_an_option_is_a_node_that_needs_its_plugin():
    feed = features.manifest("aprs.feed")
    assert feed["parent"] == "aprs" and feed["needs"] == ["aprs", "radio"]
    assert features.service_providers()["feed"]["plugin"] == "aprs.feed"       # installed with the option
    assert features.service_providers()["aprs"]["plugin"] == "aprs"
    assert graph.options_of("aprs") == ["aprs.feed", "aprs.kiss"]


def test_installing_an_option_pulls_what_it_needs_and_asks_which_sdr():
    plan = graph.plan_install("aprs.feed", have={"aprs", "traffic"})
    assert plan["choose"][0]["need"] == "sdr"
    plan = graph.plan_install("aprs.feed", have={"aprs", "traffic"}, choices={"sdr": "rtl_sdr"})
    assert plan["order"] == ["rtl_sdr", "radio", "aprs.feed"]


def test_removing_a_plugin_takes_its_options_first():
    have = {"aprs", "aprs.feed", "traffic", "radio", "rtl_sdr"}
    plan = graph.plan_remove("aprs", have, pulled={"traffic", "radio", "rtl_sdr"})
    assert plan["remove"][:2] == ["aprs.feed", "aprs"] and plan["refused_by"] == []
    assert set(plan["remove"]) == have                                   # nothing else needed what was pulled
    assert graph.plan_remove("aprs.feed", have)["remove"] == ["aprs.feed"]


def test_an_option_in_use_is_adopted_once_and_only_then(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    conn = db.connect(tmp_path / "state.db")
    db.record_installed(conn, "aprs", "2.0.0")
    assert api_setup.adopt_options(conn) == []                           # FEED not connected: left alone
    from oasis.common import devices
    did = devices.seen(conn, "rtl-sdr", "00000001")
    conn.execute("INSERT INTO assignment VALUES (?, 'rx', 'feed', 'x')", (did,))
    conn.execute("INSERT INTO assignment_service (service, device_id, port) VALUES ('feed', ?, 'rx')", (did,))
    assert api_setup.adopt_options(conn) == ["aprs.feed"]
    assert "aprs.feed" in features.installed(conn) and "aprs.feed" not in db.pulled_features(conn)
    assert "aprs.feed" in features.stale(conn)                           # its files written afresh, next
    assert api_setup.adopt_options(conn) == []
    conn.close()


def test_setup_lists_an_option_under_its_feature(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    conn = db.connect(tmp_path / "state.db")
    db.seed_station_defaults(conn)
    conn.close()
    rows = create_app().test_client().get("/api/setup/features").get_json()["features"]
    aprs = next(r for r in rows if r["id"] == "aprs")
    assert [o["id"] for o in aprs["options"]] == ["aprs.feed", "aprs.kiss"]
    assert [o["title"] for o in aprs["options"]] == ["APRS FEED", "APRS RADIO"]


def test_listening_to_satellites_takes_an_sdr_or_a_cat_radio():
    """satellites.listen needs sat_rx: the SDRs (radio) or a CAT radio (cat); neither installed, Setup asks."""
    assert set(graph.providers("sat_rx")) == {"radio", "cat"}
    plan = graph.plan_install("satellites.listen")
    assert [c["need"] for c in plan["choose"]] == ["sat_rx"]
    assert "radio" not in graph.plan_install("satellites.listen", have={"cat"})["order"]
