"""A placed alert broadcast as an APRS object through GrayWolf (aprs/broadcast.py):
the operator's choice, GrayWolf brought to it, a removal killed on the air, the
operator's own beacons never touched."""
import pytest

from oasis.common import features
from oasis.plugins.aprs import broadcast
from oasis.plugins.aprs.graywolf_api import GraywolfError
from oasis.plugins.traffic import alerts
from oasis.server.app import OASIS_REQUEST_HEADER, create_app

WRITE = {OASIS_REQUEST_HEADER: "1"}


class FakeGraywolf:
    """GrayWolf's beacons, in memory; down=True answers nothing."""

    def __init__(self, beacons=None):
        self.held = dict(beacons or {})
        self.calls, self.down, self.n = [], False, 0
        self.refuse = set()                                 # calls that fail: ("delete", id) or "send"

    def _up(self, what):
        self.calls.append(what)
        if self.down:
            raise GraywolfError("down")

    def beacons(self):
        self._up(("list",))
        return [{"id": k, **v} for k, v in self.held.items()]

    def create(self, payload):
        self._up(("create", payload.get("type"), payload.get("object_name") or payload.get("custom_info")))
        self.n += 1
        self.held[f"b{self.n}"] = payload
        return f"b{self.n}"

    def update(self, bid, payload):
        self._up(("update", bid, payload["comment"]))
        self.held[bid] = payload

    def delete(self, bid):
        self._up(("delete", bid))
        if ("delete", bid) in self.refuse or "delete" in self.refuse:
            raise GraywolfError("refused")
        self.held.pop(bid, None)

    def send_now(self, bid):
        self._up(("send", bid))
        if "send" in self.refuse:
            raise GraywolfError("refused")


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("OASIS_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(features, "installed_now", lambda: {"traffic", "aprs"})
    return tmp_path


def test_the_object_and_its_kill_frame_are_aprs():
    assert (broadcast.lat_text(47.5), broadcast.lon_text(-122.25)) == ("4730.00N", "12215.00W")
    assert broadcast.object_name("FIRE", {"FIRE01"}) == "FIRE02"
    assert broadcast.object_name("ANSHLT", set()) == "ANSHLT01" and len(broadcast.object_name("ABCDEFGHIJ", set())) == 9
    frame = broadcast.kill_frame("FIRE01", 47.5, -122.25, "/:", when=0)
    assert frame == ";FIRE01   _010000z4730.00N/12215.00W:"
    b = broadcast.object_beacon({"type": "fire", "lat": 47.5, "lon": -122.25, "note": "ridge"}, "FIRE01", "rf")
    assert (b["symbol_table"], b["symbol"], b["send_path"], b["interval"], b["comment"]) == ("/", ":", "rf", 1800, "ridge")


def test_chosen_broadcast_goes_on_air_follows_its_note_and_its_path(data):
    gw = FakeGraywolf()
    a = alerts.place("fire", 47.5, -122.25, "ridge")
    broadcast.choose(a["id"], "rf")
    v = broadcast.reconcile(gw)[a["id"]]
    assert v == {"path": "rf", "name": "FIRE01", "on_air": True} and gw.held["b1"]["object_name"] == "FIRE01"
    assert broadcast.reconcile(gw)[a["id"]]["on_air"] and not any(c[0] in ("create", "update") for c in gw.calls[-1:])
    alerts.note(a["id"], "ridge, spreading east")
    broadcast.reconcile(gw)
    assert gw.held["b1"]["comment"] == "ridge, spreading east"
    broadcast.choose(a["id"], "both")                       # a new path: off the old one, on the new
    broadcast.reconcile(gw)
    assert "b1" not in gw.held and any(c[0] == "create" and c[1] == "custom" for c in gw.calls)
    assert [b["send_path"] for b in gw.held.values()] == ["both"]


def test_local_or_removed_is_killed_on_the_air(data):
    gw = FakeGraywolf()
    a, b = alerts.place("flood", 47, -122), alerts.place("eoc", 47.1, -122.1)
    broadcast.choose(a["id"], "is_only")
    broadcast.choose(b["id"], "both")
    broadcast.reconcile(gw)
    broadcast.choose(a["id"], "")
    alerts.remove(b["id"])
    gw.calls.clear()
    v = broadcast.reconcile(gw)
    assert v == {a["id"]: {"path": "", "name": "FLOOD01", "on_air": False}}       # b forgotten once killed
    kills = [c for c in gw.calls if c[0] == "create" and c[1] == "custom"]
    assert len(kills) == 2 and all(c[2].startswith(";") and "_" in c[2] for c in kills)
    assert sum(1 for c in gw.calls if c[0] == "send") == 2 * broadcast.KILL_REPEAT and gw.held == {}


def test_the_operators_own_beacons_are_never_touched(data):
    gw = FakeGraywolf({"own": {"type": "position", "callsign": "N0CALL", "object_name": "FIRE01"}})
    a = alerts.place("fire", 47, -122)
    broadcast.choose(a["id"], "rf")
    broadcast.reconcile(gw)
    broadcast.choose(a["id"], "")
    broadcast.reconcile(gw)
    assert gw.held["own"]["callsign"] == "N0CALL"
    assert not any(c[1:2] == ("own",) for c in gw.calls if c[0] in ("delete", "update"))


def test_a_beacon_deleted_in_graywolf_is_made_again_and_graywolf_down_changes_nothing(data):
    gw = FakeGraywolf()
    a = alerts.place("fire", 47, -122)
    broadcast.choose(a["id"], "rf")
    broadcast.reconcile(gw)
    gw.held.clear()                                         # removed in GrayWolf's own UI
    broadcast.reconcile(gw)
    assert len(gw.held) == 1
    gw.down = True
    before = broadcast.load()
    broadcast.reconcile(gw)
    assert broadcast.load() == before


def test_a_path_change_never_leaves_the_old_beacon_on_the_air(data):
    # The audit, 2026-10-08: a refused delete on a path change lost the old id
    # while GrayWolf kept beaconing it.
    gw = FakeGraywolf()
    a = alerts.place("fire", 47.5, -122.25)
    broadcast.choose(a["id"], "rf")
    broadcast.reconcile(gw)
    gw.refuse = {("delete", "b1")}
    broadcast.choose(a["id"], "both")
    gw.calls.clear()
    broadcast.reconcile(gw)
    assert list(gw.held) == ["b1"] and broadcast.load()[a["id"]]["beacon"] == "b1"     # kept, nothing new
    assert not any(c[0] == "create" for c in gw.calls)                                  # no kill frame either
    gw.refuse = set()
    broadcast.reconcile(gw)                                                              # the next pass: off, then on
    assert "b1" not in gw.held and [b["send_path"] for b in gw.held.values()] == ["both"]


def test_a_removal_refused_is_retried_and_the_record_kept(data):
    gw = FakeGraywolf()
    a = alerts.place("fire", 47.5, -122.25)
    broadcast.choose(a["id"], "rf")
    broadcast.reconcile(gw)
    alerts.remove(a["id"])
    gw.refuse = {("delete", "b1")}
    broadcast.reconcile(gw)
    assert "b1" in gw.held and broadcast.load()[a["id"]]["beacon"] == "b1"
    gw.refuse = set()
    broadcast.reconcile(gw)
    assert gw.held == {} and broadcast.load() == {}


def test_the_kill_frames_beacon_is_never_left_enabled(data):
    gw = FakeGraywolf()
    a = alerts.place("fire", 47.5, -122.25)
    broadcast.choose(a["id"], "rf")
    broadcast.reconcile(gw)
    gw.refuse = {"send"}                                    # the kill frame cannot be sent
    broadcast.choose(a["id"], "")
    broadcast.reconcile(gw)
    assert gw.held == {}                                    # its beacon deleted anyway
    broadcast.choose(a["id"], "rf")
    broadcast.reconcile(gw)
    gw.refuse = {"send", ("delete", "b4")}                  # neither sent nor deleted: recorded
    alerts.remove(a["id"])
    broadcast.reconcile(gw)
    assert list(gw.held) == ["b4"] and broadcast.load()[a["id"]]["leftover"] == ["b4"]
    gw.refuse = set()
    broadcast.reconcile(gw)                                 # the next pass deletes it, then forgets the alert
    assert gw.held == {} and broadcast.load() == {}


def test_the_login_and_its_status(data, monkeypatch):
    assert broadcast.status() == "unconfigured"
    broadcast.save_login("op", "secret")
    broadcast.save_login("op", "")                          # an empty password keeps the stored one
    assert broadcast.login() == {"username": "op", "password": "secret"}
    assert oct((data / "aprs" / "graywolf.json").stat().st_mode & 0o777) == "0o600"

    class C:
        def __init__(self, u, p): pass
        reachable = staticmethod(lambda: True)
        accepted = staticmethod(lambda: False)
    assert broadcast.status(C) == "rejected"
    C.reachable = staticmethod(lambda: False)
    assert broadcast.status(C) == "unreachable"
    with pytest.raises(ValueError):
        broadcast.save_login("op\n", "x")


def test_the_routes(data, monkeypatch):
    gw = FakeGraywolf()
    monkeypatch.setattr(broadcast, "client", lambda cls=None: gw)
    monkeypatch.setattr(broadcast, "status", lambda cls=None: "ok")
    c = create_app().test_client()
    assert c.put("/api/aprs/graywolf", json={"username": "op", "password": "pw"}, headers=WRITE).status_code == 200
    assert c.get("/api/aprs/graywolf").get_json()["password_set"] is True
    a = alerts.place("fire", 47, -122)
    r = c.put(f"/api/aprs/broadcasts/{a['id']}", json={"path": "both"}, headers=WRITE)
    assert r.status_code == 200 and r.get_json()["broadcasts"][a["id"]]["on_air"] is True
    assert c.put(f"/api/aprs/broadcasts/{a['id']}", json={"path": "loud"}, headers=WRITE).get_json()["code"] == "aprs.bad_path"
    assert c.put("/api/aprs/broadcasts/nope", json={"path": "rf"}, headers=WRITE).status_code == 404
    assert c.get("/api/aprs/broadcasts").get_json()["status"] == "ok"


def test_an_object_on_and_off_the_air_is_logged_with_who(data, monkeypatch):
    from oasis.plugins.aprs import routes
    gw = FakeGraywolf()
    monkeypatch.setattr(broadcast, "client", lambda cls=None: gw)
    sent = []
    monkeypatch.setattr(routes.client, "publish_once", lambda *a, **kw: sent.append(a) or True)
    c = create_app().test_client()
    a = alerts.place("fire", 47, -122)
    c.put(f"/api/aprs/broadcasts/{a['id']}", json={"path": "rf"}, headers=WRITE)
    c.put(f"/api/aprs/broadcasts/{a['id']}", json={"path": ""}, headers=WRITE)
    on, off = [s[2] for s in sent]
    assert on["syslog"] == "aprs.syslog.object_on" and on["path"] == "RF" and on["by"]
    assert off["syslog"] == "aprs.syslog.object_off" and off["name"] == on["name"]


def test_reading_the_broadcasts_never_changes_the_air(data, monkeypatch):
    # Any screen on the LAN may read: only the POST and the PUT reach GrayWolf (the 2026-10-22 review).
    monkeypatch.setattr(broadcast, "status", lambda cls=None: "ok")
    monkeypatch.setattr(broadcast, "reconcile", lambda c=None: (_ for _ in ()).throw(AssertionError("a GET reconciled")))
    r = create_app().test_client().get("/api/aprs/broadcasts")
    assert r.status_code == 200 and r.get_json()["status"] == "ok"
