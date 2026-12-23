"""INFO BY MAIL: the catalog read from the Inquiry Server's LIST, each request
known in Pat's folders, and the routes that queue, cancel and apply. A press
never dials: nothing here calls Pat's /api/connect."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from oasis.common import db, features
from oasis.plugins.winlink import catalog, map_data, request_routes, requests, routes
from oasis.server.app import create_app

FIXTURE = Path(__file__).with_name("catalog-list.txt")      # a slice of .46's LIST reply, 2026-10-20
NOW = datetime(2026, 10, 21, 1, 0, tzinfo=timezone.utc)


def msg(mid, date, to="INQUIRY", subject="REQUEST", body="", sender="N0CALL", files=()):
    return {"MID": mid, "Date": date, "From": {"Addr": sender}, "To": [{"Addr": to}], "Subject": subject,
            "Body": body, "Files": [{"Name": f} for f in files]}


# ── the catalog ────────────────────────────────────────────────────────────────
def test_the_catalog_is_read_from_its_fixed_columns_in_latin_1():
    doc = catalog.parse(FIXTURE.read_bytes())
    assert doc["modified"] == "2026/09/28"
    assert len(doc["items"]) == 10
    by_id = {i["id"]: i for i in doc["items"]}
    assert by_id["HAM.2KEPS"] == {"cat": "SAT_KEPS", "id": "HAM.2KEPS", "size": 15960, "originated": "2026/07/15",
                                  "subject": "2 Line Keplerian Elements for Amateur Satellites"}
    assert by_id["IONOG_TUCU"]["subject"] == "Ionogram from Tucumán,Argentina"
    assert by_id["WA_ZON_OLPWS"]["size"] == 1735              # a subject that runs into SIZE


def test_a_reply_that_is_no_catalog_has_no_items():
    assert catalog.parse("Automated reply from Winlink Inquiry Server.\r\nNothing here.\r\n")["items"] == []


# ── where a request is ─────────────────────────────────────────────────────────
def state(rid, outs=(), sents=(), inbox=(), applied=None, now=NOW, can_apply=None):
    return requests.state_of(rid, list(outs), list(sents), list(inbox), applied or {}, now, can_apply)


def test_a_request_goes_get_queued_sent_reply_and_applied():
    out = msg("OUT1", "2026-10-21T00:10:00Z", body="LIST\r\n")
    sent = dict(out, MID="SENT1")
    reply = msg("IN1", "2026-10-21T00:12:00Z", to="N0CALL", subject="INQUIRY: LIST", sender="SERVICE")
    assert state("catalog")["state"] == "idle"
    assert state("catalog", outs=[out]) | {"queued": ["OUT1"]} == state("catalog", outs=[out])
    assert state("catalog", outs=[out])["state"] == "queued"
    assert state("catalog", sents=[sent])["state"] == "sent"
    r = state("catalog", sents=[sent], inbox=[reply])
    assert (r["state"], r["reply"]) == ("reply", "IN1")
    done = state("catalog", sents=[sent], inbox=[reply], applied={"catalog": {"mid": "IN1", "at": NOW.isoformat()}})
    assert (done["state"], done["at"], done["fresh"]) == ("idle", NOW.isoformat(), True)


def test_sent_with_no_reply_goes_back_to_get_after_a_day():
    sent = msg("S", "2026-10-19T00:00:00Z", body="HAM.2KEPS")
    assert state("keps", sents=[sent])["state"] == "idle"
    assert state("keps", sents=[sent], now=datetime(2026, 10, 19, 12, tzinfo=timezone.utc))["state"] == "sent"


def test_a_reply_is_only_the_inquiry_servers_and_only_for_what_was_asked():
    sent = msg("S", "2026-10-21T00:10:00Z", body="LIST")
    person = msg("P", "2026-10-21T00:12:00Z", subject="INQUIRY: LIST", sender="N0CALL")
    other = msg("O", "2026-10-21T00:12:00Z", subject="INQUIRY: HAM.2KEPS", sender="SERVICE")
    assert state("catalog", sents=[sent], inbox=[person, other])["state"] == "sent"


# The subjects as they came back on .46, 2026-10-21.
KEPS_SUBJECT = "INQUIRY - http://celestrak.org/NORAD/elements/gp.php?GROUP=amateur&FORMAT=tle"
ALERT = ("\r\nUnable to complete Inquiry: [WL2K_NEARBY] at 2026/10/21 01:09\r\nThe probable reason was: \r\n\r\n"
         "   No position report found for N0CALL - Request WL2K_NEARBY requires a current position report\r\n")


def test_keps_comes_back_titled_by_its_source():
    sent = msg("S", "2026-10-21T01:08:00Z", body="HAM.2KEPS")
    reply = msg("K", "2026-10-21T01:09:00Z", subject=KEPS_SUBJECT, sender="SERVICE")
    assert requests.is_reply("keps", reply)
    assert not requests.is_reply("nearby", reply)
    assert state("keps", sents=[sent], inbox=[reply])["state"] == "reply"


def test_an_inquiry_alert_is_failed_with_winlinks_reason():
    sent = msg("S", "2026-10-21T01:08:00Z", body="WL2K_NEARBY")
    alert = msg("A", "2026-10-21T01:09:00Z", subject="Inquiry Alert Re: WL2K_NEARBY", sender="SERVICE", body=ALERT)
    r = state("nearby", sents=[sent], inbox=[alert])
    assert (r["state"], r["alert"]) == ("failed", "A")
    assert requests.alert_reason(ALERT).startswith("No position report found")
    again = msg("S2", "2026-10-21T02:00:00Z", body="WL2K_NEARBY")
    assert state("nearby", sents=[sent, again], inbox=[alert])["state"] == "sent"


def test_another_get_waits_for_its_sources_pace_from_what_left():
    sent = msg("S", "2026-10-21T00:00:00Z", to="query@saildocs.com", body="send http://hamqsl.com/solarrss.php")
    assert state("solar", sents=[sent])["next_at"] == "2026-10-21T03:00:00+00:00"          # every 3 h
    assert state("solar", sents=[sent], now=datetime(2026, 10, 21, 3, 1, tzinfo=timezone.utc))["next_at"] is None
    assert state("solar")["next_at"] is None                                               # nothing left yet


def test_a_refusal_may_be_asked_again_at_once():
    sent = msg("S", "2026-10-21T00:50:00Z", body="WL2K_NEARBY")
    alert = msg("A", "2026-10-21T00:55:00Z", subject="Inquiry Alert Re: WL2K_NEARBY", sender="SERVICE", body=ALERT)
    r = state("nearby", sents=[sent], inbox=[alert])
    assert (r["state"], r["next_at"]) == ("failed", None)


def test_a_reply_read_in_pat_has_no_apply_and_shows_its_age():
    reply = msg("K", "2026-10-20T01:00:00Z", subject="INQUIRY: HAM.2KEPS", sender="SERVICE")
    r = state("keps", inbox=[reply], can_apply=False)
    assert (r["state"], r["fresh"]) == ("idle", True)
    assert r["at"].startswith("2026-10-20T01:00")


def test_solar_is_saildocs_reply_with_the_report_attached():
    sent = msg("S", "2026-10-21T00:10:00Z", to="query@saildocs.com", subject="Propagation",
               body="send http://hamqsl.com/solarrss.php")
    reply = msg("R", "2026-10-21T00:20:00Z", sender="query-reply@saildocs.com", subject="Re: Propagation",
                files=["solarrss.php"])
    assert requests.is_ours("solar", sent)
    assert state("solar", sents=[sent], inbox=[reply])["state"] == "reply"
    assert not requests.is_reply("solar", dict(reply, Files=[]))


def test_a_request_is_matched_by_its_ids_not_by_any_request():
    assert requests.is_ours("keps", msg("A", "2026-10-21T00:00:00Z", body="HAM.2KEPS\r\nPROP_WWV"))
    assert not requests.is_ours("keps", msg("B", "2026-10-21T00:00:00Z", body="PROP_WWV"))
    assert requests.is_ours("catalog", msg("C", "2026-10-21T00:00:00Z", to="INQUIRY@winlink.org", body="LIST"))


def test_the_message_is_one_id_per_line_to_inquiry():
    assert requests.body_of("nearby") == "WL2K_NEARBY"
    assert requests.inquiry_body(["PROP_WWV", "HAM.2KEPS"]) == "PROP_WWV\r\nHAM.2KEPS"
    payload, ctype = requests.message("INQUIRY", "REQUEST", "LIST", NOW)
    text = payload.decode()
    assert ctype.startswith("multipart/form-data; boundary=")
    for field, value in (("to", "INQUIRY"), ("subject", "REQUEST"), ("body", "LIST"), ("date", "2026-10-21T01:00:00Z")):
        assert f'name="{field}"\r\n\r\n{value}\r\n' in text


# ── the routes, against a Pat of our own ───────────────────────────────────────
class FakePat:
    def __init__(self, out=(), sent=(), inbox=()):
        self.box = {"out": list(out), "sent": list(sent), "in": list(inbox)}
        self.calls = []

    def __call__(self, path, method="GET", body=None, headers=None):
        self.calls.append((method, path, body))
        assert "/api/connect" not in path
        parts = path.split("/")
        if method == "GET" and len(parts) == 4:                       # /api/mailbox/<box>
            return 200, json.dumps(self.box[parts[3]])
        if method == "GET" and len(parts) == 5:
            found = next((m for m in self.box[parts[3]] if m["MID"] == parts[4]), None)
            return (200, json.dumps(found)) if found else (404, "")
        if method == "GET" and len(parts) == 6:
            return 200, "<solar><solardata><updated>20 Oct 2026 2300 GMT</updated></solardata></solar>"
        if method == "POST" and path == "/api/mailbox/out":
            self.box["out"].append(msg(f"Q{len(self.calls)}", "2026-10-21T01:00:00Z", body="queued"))
            return 201, "Message posted (0.00 kB)"
        if method == "POST" and path == "/api/posreport":
            return 200, "Position update posted"
        if method == "DELETE":
            self.box["out"] = [m for m in self.box["out"] if m["MID"] != parts[4]]
            return 200, ""
        return 404, ""


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    db.connect(tmp_path / "state.db").close()
    return tmp_path


@pytest.fixture
def app(data, monkeypatch):
    monkeypatch.setattr(features, "installed_now", lambda: {"winlink"})
    return create_app().test_client()


H = {"X-OASIS-Request": "1"}


def test_the_drawer_reads_every_request_and_the_outbox(app, monkeypatch):
    pat = FakePat(out=[msg("X", "2026-10-21T00:00:00Z", to="N0CALL", body="hello")])
    monkeypatch.setattr(routes, "_pat", pat)
    d = app.get("/api/winlink/requests").get_json()
    assert d["pat"] and d["outbox"] == 1
    assert [r["id"] for r in d["rows"]] == requests.ORDER
    assert all(r["state"] == "idle" for r in d["rows"])


def test_pat_down_is_said_not_an_error(app, monkeypatch):
    monkeypatch.setattr(routes, "_pat", lambda *a, **k: (None, "down"))
    d = app.get("/api/winlink/requests").get_json()
    assert d["ok"] and not d["pat"]
    assert app.post("/api/winlink/requests/keps/get", headers=H).status_code == 503


def test_get_queues_in_pats_outbox_and_a_second_get_is_refused(app, monkeypatch):
    pat = FakePat()
    monkeypatch.setattr(routes, "_pat", pat)
    assert app.post("/api/winlink/requests/keps/get", headers=H).status_code == 200
    posted = [c for c in pat.calls if c[0] == "POST"]
    assert posted[0][1] == "/api/mailbox/out" and b"HAM.2KEPS" in posted[0][2]
    pat.box["out"] = [msg("Q", "2026-10-21T01:00:00Z", body="HAM.2KEPS")]
    r = app.post("/api/winlink/requests/keps/get", headers=H)
    assert (r.status_code, r.get_json()["code"]) == (409, "winlink.request_queued")


def test_get_is_refused_before_the_wait_is_over(app, monkeypatch):
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    monkeypatch.setattr(routes, "_pat", FakePat(sent=[msg("S", now, body="HAM.2KEPS")]))
    r = app.post("/api/winlink/requests/keps/get", headers=H)
    assert (r.status_code, r.get_json()["code"]) == (429, "winlink.request_too_soon")


def test_cancel_takes_it_out_of_the_outbox(app, monkeypatch):
    pat = FakePat(out=[msg("Q", "2026-10-21T01:00:00Z", body="HAM.2KEPS"), msg("Z", "2026-10-21T01:00:00Z", to="N0CALL")])
    monkeypatch.setattr(routes, "_pat", pat)
    assert app.post("/api/winlink/requests/keps/cancel", headers=H).get_json()["removed"] == 1
    assert [m["MID"] for m in pat.box["out"]] == ["Z"]                 # the operator's own mail stays


def test_nearby_needs_a_position_and_reports_it_first(app, data, monkeypatch):
    pat = FakePat()
    monkeypatch.setattr(routes, "_pat", pat)
    monkeypatch.setattr(request_routes, "_position", lambda: None)
    assert app.post("/api/winlink/requests/nearby/get", headers=H).get_json()["code"] == "winlink.no_position"
    monkeypatch.setattr(request_routes, "_position", lambda: (47.6, -122.3))
    assert app.post("/api/winlink/requests/nearby/get", headers=H).status_code == 200
    posts = [c[1] for c in pat.calls if c[0] == "POST"]
    assert posts == ["/api/posreport", "/api/mailbox/out"]


def test_apply_reads_the_catalog_and_records_it(app, data, monkeypatch):
    sent = msg("S", "2026-10-21T00:10:00Z", body="LIST")
    reply = msg("IN", "2026-10-21T00:12:00Z", to="N0CALL", subject="INQUIRY: LIST", sender="SERVICE",
                body=FIXTURE.read_bytes().decode("latin-1"))
    monkeypatch.setattr(routes, "_pat", FakePat(sent=[sent], inbox=[reply]))
    row = next(r for r in app.get("/api/winlink/requests").get_json()["rows"] if r["id"] == "catalog")
    assert row["state"] == "reply"
    assert app.post("/api/winlink/requests/catalog/apply", headers=H).status_code == 200
    assert len(catalog.load()["items"]) == 10
    row = next(r for r in app.get("/api/winlink/requests").get_json()["rows"] if r["id"] == "catalog")
    assert row["state"] == "idle" and row["fresh"]
    assert app.post("/api/winlink/requests/catalog/apply", headers=H).status_code == 409


def test_solars_reply_is_handed_to_the_browser(app, monkeypatch):
    sent = msg("S", "2026-10-21T00:10:00Z", to="query@saildocs.com", body="send http://hamqsl.com/solarrss.php")
    reply = msg("R", "2026-10-21T00:20:00Z", sender="query-reply@saildocs.com", files=["solarrss.php"])
    monkeypatch.setattr(routes, "_pat", FakePat(sent=[sent], inbox=[reply]))
    d = app.get("/api/winlink/requests/solar/reply").get_json()
    assert d["mid"] == "R" and "<solardata>" in d["xml"]


def test_choose_queues_only_what_the_catalog_lists(app, data, monkeypatch):
    catalog.save(catalog.parse(FIXTURE.read_bytes()), NOW.isoformat())
    pat = FakePat()
    monkeypatch.setattr(routes, "_pat", pat)
    bad = app.post("/api/winlink/catalog/request", json={"ids": ["PROP_WWV", "NOT_THERE"]}, headers=H)
    assert bad.get_json()["code"] == "winlink.bad_items"
    assert app.post("/api/winlink/catalog/request", json={"ids": ["PROP_WWV", "HAM.2KEPS"]}, headers=H).status_code == 200
    assert b"PROP_WWV\r\nHAM.2KEPS" in [c for c in pat.calls if c[0] == "POST"][0][2]


def test_keps_applies_only_where_a_feature_declares_it(app, data, monkeypatch):
    sent = msg("S", "2026-10-21T01:08:00Z", body="HAM.2KEPS")
    reply = msg("K", "2026-10-21T01:09:00Z", subject=KEPS_SUBJECT, sender="SERVICE", body="TLE")
    monkeypatch.setattr(routes, "_pat", FakePat(sent=[sent], inbox=[reply]))
    monkeypatch.setattr(request_routes, "_consumer", lambda rid: None)
    row = next(r for r in app.get("/api/winlink/requests").get_json()["rows"] if r["id"] == "keps")
    assert (row["state"], row["apply"]) == ("idle", None)                 # read in Pat
    got = []
    monkeypatch.setattr(request_routes, "_consumer", lambda rid: "x:y" if rid == "keps" else None)
    monkeypatch.setattr(features, "entry", lambda ref: lambda body: got.append(body) or {"updated": 3, "missing": 1})
    row = next(r for r in app.get("/api/winlink/requests").get_json()["rows"] if r["id"] == "keps")
    assert (row["state"], row["apply"]) == ("reply", "keps")
    d = app.post("/api/winlink/requests/keps/apply", headers=H).get_json()
    assert d["result"] == {"updated": 3, "missing": 1} and got == ["TLE"]


def test_the_satellites_plugin_declares_the_keps_reply():
    assert features.manifests()["satellites"]["winlink_inquiry"]["keps"] == "oasis.plugins.satellites.keps:apply"
    features.entry(features.manifests()["satellites"]["winlink_inquiry"]["keps"])       # it resolves


def test_an_unknown_request_is_refused(app, monkeypatch):
    monkeypatch.setattr(routes, "_pat", FakePat())
    assert app.post("/api/winlink/requests/nothing/get", headers=H).status_code == 404


def test_apply_puts_nearby_on_the_map(app, data, monkeypatch):
    body = (" List of users nearby N0CALL\r\n"
            "N0CALL         0.0 @ 180   47-33.75N 122-02.50W  2026/10/21 01:08  \r\n"
            "N1CALL         1.9 @ 275   47-33.91N 122-05.27W  2026/10/15 20:34  =20\r\n")
    sent = msg("S", "2026-10-21T01:00:00Z", body="WL2K_NEARBY")
    reply = msg("IN", "2026-10-21T01:32:00Z", to="N0CALL", subject="INQUIRY: WL2K_NEARBY", sender="SERVICE", body=body)
    monkeypatch.setattr(routes, "_pat", FakePat(sent=[sent], inbox=[reply]))
    r = app.post("/api/winlink/requests/nearby/apply", headers=H).get_json()
    assert r["result"] == {"stations": 1, "recent": 0}            # older than 24 h: kept, not drawn
    assert map_data.nearby_path().is_file()


def test_a_nearby_reply_that_is_no_table_is_refused(app, data, monkeypatch):
    sent = msg("S", "2026-10-21T01:00:00Z", body="WL2K_NEARBY")
    reply = msg("IN", "2026-10-21T01:32:00Z", to="N0CALL", subject="INQUIRY: WL2K_NEARBY", sender="SERVICE", body="?")
    monkeypatch.setattr(routes, "_pat", FakePat(sent=[sent], inbox=[reply]))
    assert app.post("/api/winlink/requests/nearby/apply", headers=H).get_json()["code"] == "winlink.reply_unreadable"
