import uuid

import pytest

from oasis.common import db, features
from oasis.plugins.eoc import routes
from oasis.server.app import create_app


@pytest.fixture
def web(monkeypatch):
    with db.connect() as conn:
        db.seed_station_defaults(conn)
        db.record_installed(conn, "eoc", "2.354.0")
    conn.close()
    monkeypatch.setattr(routes.client, "publish", lambda *args: True)
    return create_app().test_client()


def post(web, seq, kind, text, **fields):
    doc = {"seq": seq, "kind": kind, "text": text, "token": str(uuid.uuid4()), **fields}
    return web.post("/api/eoc/event", json=doc, headers={"X-OASIS-Request": "1"})


def test_console_is_optional(web, monkeypatch):
    for path in ["/eoc", "/eoc/", "/plugins/eoc/"]:
        assert b"/plugins/eoc/eoc.js" in web.get(path).data
    assert b"eoc.js" not in web.get("/").data
    layout = web.get("/api/layout").json
    assert "eoc" not in {p["id"] for p in layout["panels"]}
    assert "incident_log" in layout["capabilities"]
    assert all("eoc" not in g["panels"] for g in layout["groups"])
    assert "eoc" not in {s["key"] for s in layout["nav"]}
    monkeypatch.setattr(features, "installed_now", lambda: set())
    for path in ["/eoc", "/api/eoc", "/plugins/eoc/"]:
        assert web.get(path).status_code == 404
    layout = web.get("/api/layout").json
    for key in ("panels", "groups"):
        assert "eoc" not in {item["id"] for item in layout[key]}


def test_incident_handoff(web):
    assert web.get("/api/eoc").json["seq"] == 0
    assert post(web, 0, "note", "early").status_code == 400
    assert post(web, 0, "start", "Exercise").json["seq"] == 1
    token = str(uuid.uuid4())
    for _ in range(2):
        assert post(web, 1, "watch", "Check in", token=token).json["seq"] == 2
    assert post(web, 1, "note", "late").status_code == 409
    assert post(web, 2, "ack", "Check in", ref=2).json["seq"] == 3
    assert post(web, 3, "ack", "Check in", ref=2).status_code == 409
    assert [e["kind"] for e in web.get("/api/eoc?since=1").json["events"]] == ["watch", "ack"]
    assert post(web, 3, "start", "Other").json["seq"] == 4
    assert [e["text"] for e in web.get("/api/eoc?since=3").json["events"]] == ["Other"]


def test_invalid_position_does_not_change_log(web):
    post(web, 0, "start", "Exercise")
    assert post(web, 1, "place", "Post", type="icp", lat=91, lon=0).status_code == 400
    assert post(web, 1, "place", "Post", type="icp", lat=0, lon=0).json["seq"] == 2
    assert web.get("/api/eoc").json["events"][-1]["lat"] == 0


def test_viewing_does_not_grant_write_access(web):
    assert web.post("/api/eoc/event", json={}).status_code == 403
    r = web.post("/api/eoc/event", json={}, headers={"X-OASIS-Request": "1"},
                 environ_base={"REMOTE_ADDR": "192.0.2.1"})
    assert r.status_code == 403


def test_live_screen_changes_and_archive_boundaries(web, monkeypatch):
    changes = []
    monkeypatch.setattr(routes.client, "publish", lambda topic, data: changes.append((topic, data)))
    post(web, 0, "start", "Drill")
    assert post(web, 1, "route", "A").status_code == 400
    assert post(web, 1, "team", "A", type="team").json["seq"] == 2
    assert post(web, 2, "route", "A").json["seq"] == 3
    assert post(web, 3, "message", "Check local log").json["seq"] == 4
    assert post(web, 4, "start", "Next").json["seq"] == 5
    assert post(web, 5, "site", "A").status_code == 400
    assert changes == [("eoc.changed", {"seq": seq}) for seq in range(1, 6)]
    assert web.get("/api/eoc?since=4").json["events"][0]["text"] == "Next"


@pytest.fixture
def radio(web, monkeypatch):
    class Fake:
        allowed = True
        changes = []
        calls = []
        logs = []
        uncertain = False
        cursors = []
        notify = None
        offline = False

        def direct_allowed(self, call):
            return self.allowed

        def send_message(self, call, text):
            self.calls.append((call, text))
            assert web.get("/api/eoc").json["events"][-1]["kind"] == "direct"
            if self.notify:
                self.notify()
            if self.uncertain:
                raise routes.GraywolfError("timeout")
            return dict(id=12, direction="out", thread_kind="dm", peer_call=call, status="queued")

        def messages(self, since, cursor):
            self.cursors.append(cursor)
            if self.offline:
                raise routes.GraywolfError("offline")
            return self.changes[int(cursor or 0):], str(len(self.changes))

    fake = Fake()
    monkeypatch.setattr(routes.broadcast, "client", lambda: fake)
    monkeypatch.setattr(routes.client, "publish_once", lambda *args: fake.logs.append(args) or True)
    with db.connect() as conn:
        for feature in ["traffic", "aprs", "eoc.aprs"]:
            db.record_installed(conn, feature, "2.355.0")
    conn.close()
    post(web, 0, "start", "Exercise")
    post(web, 1, "team", "A", type="team")
    assert post(web, 2, "link", "A", call="n0call-7").json["seq"] == 3
    return fake


def test_remove_team_closes_binding_and_keeps_history(web, radio):
    assert post(web, 2, "remove_team", "A").status_code == 409
    assert post(web, 3, "remove_team", "Missing").status_code == 400
    token = str(uuid.uuid4())
    for _ in range(2):
        assert post(web, 3, "remove_team", "a", token=token).json["seq"] == 5
    events = web.get("/api/eoc").json["events"]
    assert [e["kind"] for e in events] == ["start", "team", "link", "unlink", "remove_team"]
    assert events[3]["call"] == "N0CALL-7"
    for kind in ("remove_team", "route", "site", "free", "voice"):
        assert post(web, 5, kind, "A").status_code == 400
    assert post(web, 5, "link", "A", call="N0CALL-7").status_code == 409
    assert post(web, 5, "direct", "Check", team="A", call="N0CALL-7").status_code == 409
    assert post(web, 5, "team", "A", type="team").json["seq"] == 6
    assert post(web, 6, "link", "A", call="N0CALL-7").json["seq"] == 7
    assert not radio.calls


def test_remove_team_releases_zone(web, monkeypatch):
    monkeypatch.setattr(routes, "zone_ids", lambda name: {"1"})
    post(web, 0, "start", "Exercise")
    post(web, 1, "team", "A", type="team")
    post(web, 2, "overlay", "areas")
    assert post(web, 3, "assign", "A", overlay="areas", zone="1").json["seq"] == 4
    assert post(web, 4, "remove_team", "A").json["seq"] == 5
    assert post(web, 5, "assign", "A", overlay="areas", zone="1").status_code == 400
    assert post(web, 5, "overlay", "other").json["seq"] == 6


def test_link_dispatch_and_token(web, radio):
    for call in ["N0CALL", "ALL-7", "N0CALL-16", "N0CALL-01", "ALL", "BLN1A-7"]:
        assert post(web, 3, "link", "A", call=call).status_code == 400
    for text in [" ", "x"*68, "a\nb", "ack{1", "ș"]:
        assert post(web, 3, "direct", text, team="A", call="N0CALL-7").status_code == 400
    assert post(web, 3, "direct", "Check", team="A", call="N0CALL-8").status_code == 409
    assert post(web, 3, "team", "B", type="team").status_code == 200
    assert post(web, 4, "link", "B", call="N0CALL-7").status_code == 409
    assert post(web, 4, "link", "B", call="N0CALL-8").status_code == 200
    args = dict(team="A", call="N0CALL-7", token=str(uuid.uuid4()))
    assert post(web, 3, "direct", "Check", **args).status_code == 409
    radio.allowed = False
    assert post(web, 5, "direct", "Check", **args).status_code == 503
    radio.allowed = True
    assert web.post("/api/eoc/event", json=dict(kind="direct", text="Check", seq=5, **args),
                    headers={"X-OASIS-Request": "1"}, environ_base={"REMOTE_ADDR": "192.0.2.1"}).status_code == 403
    for _ in range(2):
        assert post(web, 5, "direct", "Check", **args).json["seq"] == 6
    assert radio.calls == [("N0CALL-7", "Check")]
    assert len(radio.logs) == 1 and "Check" not in repr(radio.logs)
    assert radio.logs[0][2]["by"] and radio.logs[0][2]["call"] == "N0CALL-7"
    assert web.get("/api/eoc").json["events"][-1]["status"] == "queued"
    radio.changes = [dict(message=dict(id=i, direction="out", peer_call="N0CALL-7",
                                       thread_kind="dm", status="acked")) for i in (10, 12)]
    assert web.get("/api/eoc/messages").json["ok"]
    [ack] = web.get("/api/eoc?since=7").json["events"]
    assert (ack["status"], ack["ref"]) == ("acked", 6)


def test_receive_replay_and_incident(web, radio):
    row = dict(id=5, thread_kind="dm", peer_call="N0CALL-7", from_call="N0CALL-7",
               direction="in", received_at=routes.datetime.now(routes.timezone.utc).isoformat(), text="Reply")
    radio.changes = [dict(message=dict(row, id=idx, text="private", **extra)) for idx, extra in enumerate([
        dict(thread_kind="tactical"), dict(kind="invite"), dict(peer_call="N0CALL-8", from_call="N0CALL-8"),
        dict(received_at="2000-01-01T00:00:00Z"), dict(is_bulletin=True)])] + [dict(message=row)]
    for _ in range(2):
        assert web.get("/api/eoc/messages").json == {"ok": True}
    [reply] = web.get("/api/eoc?since=3").json["events"]
    assert reply["text"] == "Reply" and reply["team"] == "A"
    assert post(web, 4, "unlink", "A", call="N0CALL-7").json["seq"] == 5
    assert post(web, 5, "direct", "Check", team="A", call="N0CALL-7").status_code == 409
    radio.changes.append(dict(message=dict(row, id=6, received_at=routes.datetime.now(routes.timezone.utc).isoformat())))
    web.get("/api/eoc/messages")
    assert web.get("/api/eoc").json["seq"] == 5
    post(web, 5, "start", "Next")
    web.get("/api/eoc/messages")
    assert [e["text"] for e in web.get("/api/eoc").json["events"]] == ["Next"]


def test_no_retry_after_timeout_and_no_login(web, radio, monkeypatch):
    radio.uncertain = True
    for _ in range(2):
        assert post(web, 3, "direct", "Check", team="A", call="N0CALL-7", token="same-token-123").json["ok"]
    assert len(radio.calls) == 1
    monkeypatch.setattr(routes.broadcast, "client", lambda: None)
    assert web.get("/api/eoc/messages").status_code == 503
    assert post(web, 4, "direct", "Check", team="A", call="N0CALL-7").status_code == 503
    assert post(web, 4, "message", "LAN").json["ok"]


@pytest.mark.parametrize("action", ["audit_failure", "unlink", "relink", "start", "remove_team"])
def test_cancel_during_audit(web, radio, monkeypatch, action):
    def audit(*args):
        if action == "audit_failure":
            return False
        if action == "remove_team":
            assert post(web, 4, "remove_team", "A").json["seq"] == 6
            assert post(web, 6, "team", "A", type="team").json["ok"]
            assert post(web, 7, "link", "A", call="N0CALL-7").json["ok"]
        elif action == "start":
            assert post(web, 4, "start", "Next").json["ok"]
        else:
            assert post(web, 4, "unlink", "A", call="N0CALL-7").json["ok"]
            if action == "relink":
                assert post(web, 5, "link", "A", call="N0CALL-7").json["ok"]
        return True

    monkeypatch.setattr(routes.client, "publish_once", audit)
    assert post(web, 3, "direct", "Check", team="A", call="N0CALL-7").json["ok"]
    assert not radio.calls
    events = web.get("/api/eoc").json["events"]
    if action == "start":
        assert [e["text"] for e in events] == ["Next"]
    else:
        assert events[-1]["status"] == "failed"


def test_two_screens_recover_notification_during_send(web, radio):
    second = web.application.test_client()
    endpoint = "/api/eoc/messages"
    args = dict(team="A", call="N0CALL-7", token=str(uuid.uuid4()))
    ack = dict(id=12, direction="out", peer_call="N0CALL-7", thread_kind="dm", status="acked")

    def notify():
        radio.changes.append(dict(id=12, message=ack))
        assert second.get(endpoint).json["ok"]

    radio.notify = notify
    assert post(web, 3, "direct", "Check", **args).json["ok"]
    assert web.get(endpoint).json["ok"]
    assert second.get(endpoint).json["ok"]
    assert radio.cursors == ["", "", "1"]
    radio.offline = True
    assert second.get(endpoint).status_code == 503
    reply = dict(id=13, thread_kind="dm", peer_call="N0CALL-7", from_call="N0CALL-7",
                 direction="in", received_at=routes.datetime.now(routes.timezone.utc).isoformat(), text="Reply")
    radio.changes.extend([dict(id=12, message=ack), dict(id=13, message=reply)])
    radio.offline = False
    assert web.get(endpoint).json["ok"]
    assert second.get(endpoint).json["ok"]
    assert radio.cursors[-3:] == ["1", "1", "3"]
    assert post(second, 3, "direct", "Check", **args).json["ok"]
    assert radio.calls == [("N0CALL-7", "Check")]
    events = web.get("/api/eoc?since=3").json["events"]
    assert events == second.get("/api/eoc?since=3").json["events"]
    assert [e.get("status", e["kind"]) for e in events] == ["direct", "queued", "acked", "reply"]


def test_late_dispatch_response_cannot_cross_incidents(web, radio):
    radio.notify = lambda: post(web, 4, "start", "Next")
    assert post(web, 3, "direct", "Check", team="A", call="N0CALL-7").json["ok"]
    assert [e["text"] for e in web.get("/api/eoc").json["events"]] == ["Next"]


def test_zones_are_incident_scoped_and_protect_assignments(web):
    import json
    from oasis.common import maps

    folder = maps.overlays_dir()
    folder.mkdir(parents=True, exist_ok=True)
    polygon = [[[0, 0], [1, 0], [1, 1], [0, 0]]]
    features = [
        dict(type="Feature", properties=dict(zone=1.0, name="North"),
             geometry=dict(type="Polygon", coordinates=polygon)),
        dict(type="Feature", id="south", properties={},
             geometry=dict(type="MultiPolygon", coordinates=[polygon])),
    ]
    for name in ("areas", "other"):
        (folder / f"{name}.geojson").write_text(json.dumps(dict(type="FeatureCollection", features=features)))
    (folder / "broken.geojson").write_text("{")
    post(web, 0, "start", "Drill")
    for name in ("../areas", "missing", "broken"):
        assert post(web, 1, "overlay", name).status_code == 400
    assert post(web, 1, "overlay", "areas").json["seq"] == 2
    post(web, 2, "team", "A", type="team")
    post(web, 3, "team", "B", type="team")
    for name, zone in (("unknown", "1"), ("A", "missing")):
        assert post(web, 4, "assign", name, overlay="areas", zone=zone).status_code == 400
    assert post(web, 4, "assign", "A", overlay="areas", zone="1").json["seq"] == 5
    assert post(web, 4, "assign", "B", overlay="areas", zone="1").status_code == 409
    assert post(web, 5, "assign", "B", overlay="areas", zone="1").json["seq"] == 6
    post(web, 6, "site", "A")
    post(web, 7, "free", "B")
    assert post(web, 8, "overlay", "other").status_code == 400
    assert post(web, 8, "assign", "A", overlay="areas", zone="south").json["seq"] == 9
    (folder / "areas.geojson").unlink()
    assert post(web, 9, "assign", "B", overlay="areas", zone="1").status_code == 400
    assert web.get("/api/eoc").json["events"][-1]["zone"] == "south"
    post(web, 9, "free", "A")
    assert post(web, 10, "overlay", "other").json["seq"] == 11
    post(web, 11, "start", "Next")
    assert post(web, 12, "assign", "A", overlay="other", zone="1").status_code == 400


def test_place_deadline_and_identity(web, monkeypatch):
    from types import SimpleNamespace

    now = 1000
    monkeypatch.setattr(routes, "time", SimpleNamespace(time=lambda: now))
    post(web, 0, "start", "Drill")
    point = dict(lat=1, lon=2)
    for fields in (dict(until=now), dict(until=True), dict(until="bad"), dict(duration=60),
                   dict(duration=3600, until=2000), dict(until=10**15)):
        assert post(web, 1, "place", "Post", type="aid", **point, **fields).status_code == 400
    assert post(web, 1, "team", "A", type="team", duration=3600).status_code == 400
    token = str(uuid.uuid4())
    assert post(web, 1, "place", "Post", type="aid", token=token, until=2000, **point).json["seq"] == 2
    assert post(web, 2, "move", "Post", ref=2, lat=3, lon=4).json["seq"] == 3
    assert post(web, 3, "remove", "Post", ref=2).status_code == 400
    now = 2000
    assert post(web, 1, "place", "Post", type="aid", token=token, until=2000, **point).json["seq"] == 2
    assert post(web, 3, "move", "Post", ref=3, **point).status_code == 400
    post(web, 3, "place", "Post", type="aid", duration=3600, **point)
    post(web, 4, "move", "Post", ref=4, **point)
    now += 3600
    assert post(web, 5, "remove", "Post", ref=5).status_code == 400
    post(web, 5, "place", "Post", type="aid", duration=14400, **point)
    assert post(web, 6, "remove", "post", ref=6).json["seq"] == 7
    assert post(web, 7, "move", "Post", ref=6, **point).status_code == 400
    assert len(web.get("/api/eoc").json["events"]) == 7


def test_individual_tracking_is_incident_only_and_receive_only(web, radio):
    for call in ("N0CALL-*", "N0CALL-0", "N0CALL-16", "N0CALL-01", "N0CALLX", "PERSON"):
        assert post(web, 3, "follow", call).status_code == 400
    assert post(web, 3, "follow", "N0CALL-4", team="A").status_code == 400
    token = str(uuid.uuid4())
    for _ in range(2):
        assert post(web, 3, "follow", "n0call-4", token=token).json["seq"] == 4
    assert post(web, 4, "follow", "N0CALL-4").status_code == 409
    assert post(web, 4, "follow", "N0CALL").json["seq"] == 5
    assert post(web, 5, "direct", "Check", team="N0CALL-4", call="N0CALL-4").status_code == 409
    assert post(web, 5, "voice", "N0CALL-4").status_code == 400
    assert post(web, 5, "unfollow", "N0CALL-4").json["seq"] == 6
    assert post(web, 6, "unfollow", "N0CALL-4").status_code == 409
    assert [r["text"] for r in web.get("/api/eoc?since=3").json["events"]] == ["N0CALL-4", "N0CALL", "N0CALL-4"]
    post(web, 6, "start", "Next")
    assert post(web, 7, "unfollow", "N0CALL").status_code == 409
    assert post(web, 7, "follow", "N0CALL").json["seq"] == 8
    assert not radio.calls


def test_individual_tracking_needs_eoc_aprs(web):
    post(web, 0, "start", "Exercise")
    assert post(web, 1, "follow", "N0CALL-4").status_code == 409


def test_workspace_requires_a_station_source_but_not_eoc_messaging(web, monkeypatch):
    assert web.get("/api/eoc").json["traffic"] is False
    monkeypatch.setattr(features, "installed_now", lambda: {"eoc", "traffic", "aprs"})
    snapshot = web.get("/api/eoc").json
    assert snapshot["traffic"] is True
    assert snapshot["aprs"] is False
    for path in ("eoc/workspace.js", "traffic/workspace.js", "traffic/map/field.js", "traffic/map/history.js"):
        assert web.get("/plugins/" + path).status_code == 200


def test_wall_returns_only_pending_watches_for_the_active_incident(web):
    def snapshot():
        response = web.get("/api/eoc/watch")
        assert response.status_code == 200
        return response.json

    assert snapshot() == {"ok": True, "seq": 0, "start": 0, "watches": []}
    assert post(web, 0, "start", "Exercise").status_code == 200
    assert post(web, 1, "note", "Log only").status_code == 200
    assert post(web, 2, "watch", "Check in").status_code == 200
    assert post(web, 3, "message", "Local only").status_code == 200
    assert post(web, 4, "watch", "Check in").status_code == 200
    data = snapshot()
    assert data["start"] == 1 and data["seq"] == 5
    assert [(w["seq"], w["text"]) for w in data["watches"]] == [(3, "Check in"), (5, "Check in")]
    assert all(set(w) == {"seq", "at", "author", "text"} for w in data["watches"])
    assert post(web, 5, "ack", "Check in", ref=3).status_code == 200
    assert snapshot()["watches"] == data["watches"][1:]
    assert post(web, 6, "start", "Next").status_code == 200
    assert snapshot() == {"ok": True, "seq": 7, "start": 7, "watches": []}
