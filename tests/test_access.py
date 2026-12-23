"""Station access in oasis-web (server/access.py, api_access.py): every write
has a level, master needs the PIN's session, and with no PIN only the station's
own screen. Station access spec, step 3."""
import pytest

from oasis.common import features, station_pin
from oasis.server import access, api_access
from oasis.server.app import create_app

H = {"X-OASIS-Request": "1"}


@pytest.fixture
def app():
    return create_app()


def _owners(app):
    owner = {}
    for pid, m in features.manifests().items():
        if m.get("routes"):
            owner[features.entry(m["routes"]).name] = pid
    return owner


def test_every_write_declares_its_level(app):
    owner = _owners(app)
    missing = []
    for rule in app.url_map.iter_rules():
        if not rule.rule.startswith("/api/"):
            continue
        bp = rule.endpoint.split(".")[0] if "." in rule.endpoint else None
        pid = owner.get(bp)
        for method in sorted(rule.methods & access.WRITES):
            key = f"{method} {rule.rule}"
            declared = access.CORE if pid is None else (features.manifest(pid).get("access") or {})
            if key not in declared:
                missing.append(f"{pid or 'core'}: {key}")
    assert missing == []


def test_declared_levels_name_real_routes_and_real_levels(app):
    routes = {f"{m} {r.rule}" for r in app.url_map.iter_rules() for m in r.methods}
    for pid, m in features.manifests().items():
        for key, lvl in (m.get("access") or {}).items():
            assert lvl in access.LEVELS and key in routes, (pid, key)
    assert all(k in routes for k in access.CORE)


def test_reads_are_open_and_an_undeclared_write_is_master():
    assert access.level("GET", "/api/setup/features") == access.OPEN
    assert access.level("POST", "/api/nothing") == access.MASTER
    assert access.level("POST", "/api/x", "p", manifest=lambda pid: {"access": {"POST /api/x": "open"}}) == access.OPEN
    assert access.level("POST", "/api/x", "p", manifest=lambda pid: {"access": {"POST /api/x": "maybe"}}) == access.MASTER


def test_master_with_no_pin_is_the_stations_own_screen_only():
    assert access.allowed(access.MASTER, "127.0.0.1", None, pin_set=False) is None
    assert access.allowed(access.MASTER, "::1", None, pin_set=False) is None
    assert access.allowed(access.MASTER, "192.168.1.20", None, pin_set=False) == access.NO_PIN
    assert access.allowed(access.OPEN, "192.168.1.20", None, pin_set=True) is None
    assert access.allowed(access.APPROVED, "192.168.1.20", None, pin_set=True) == access.NEEDS_DEVICE


def test_with_a_pin_even_the_station_screen_needs_a_session():
    s = access.Sessions(clock=lambda: 0)
    assert access.allowed(access.MASTER, "127.0.0.1", None, pin_set=True, sessions=s) == access.NEEDS_PIN
    token = s.new()
    assert access.allowed(access.MASTER, "192.168.1.20", token, pin_set=True, sessions=s) is None


def test_a_session_ends_idle_at_its_maximum_or_on_lock():
    now = [0.0]
    s = access.Sessions(clock=lambda: now[0])
    token = s.new()
    now[0] = access.IDLE_S - 1
    assert s.valid(token)                                   # touched: idle starts again
    now[0] += access.IDLE_S + 1
    assert not s.valid(token)
    now[0] = 0.0
    token = s.new()
    for _ in range(int(access.MAX_S / 600) + 1):
        now[0] += 600
        s.valid(token)
    assert not s.valid(token)                               # in use, but past MAX_S
    token = s.new()
    s.end(token)
    assert not s.valid(token)


def test_the_pin_check_reads_oasis_pins_answer():
    def run(out):
        return lambda *a, **kw: type("R", (), {"stdout": out})()
    assert access.check_pin("246813", run=run("ok\n")) == ("ok", 0)
    assert access.check_pin("246813", run=run("wait 60\n")) == ("wait", 60)
    assert access.check_pin("246813", run=run("junk")) == ("error", 0)
    seen = {}
    access.check_pin("246813", run=lambda argv, **kw: seen.update(argv=argv, input=kw["input"]) or run("ok")())
    assert "246813" not in " ".join(seen["argv"]) and seen["input"] == "246813\n"


# -- through the server ------------------------------------------------------------

def test_a_master_write_from_the_network_asks_for_the_pin_then_goes(app, monkeypatch):
    monkeypatch.setattr(station_pin, "is_set", lambda *a: True)
    monkeypatch.setattr(access, "check_pin", lambda pin: ("ok", 0) if pin == "246813" else ("wrong", 0))
    monkeypatch.setattr(api_access, "_event", lambda *a, **kw: None)
    c = app.test_client()
    env = {"REMOTE_ADDR": "192.168.1.20"}
    r = c.post("/api/wifi/forget", headers=H, environ_base=env)
    assert r.status_code == 401 and r.get_json()["code"] == "access.needs_pin"
    assert c.post("/api/access/unlock", json={"pin": "135792"}, headers=H, environ_base=env).status_code == 401
    r = c.post("/api/access/unlock", json={"pin": "246813"}, headers=H, environ_base=env)
    assert r.status_code == 200 and "HttpOnly" in r.headers["Set-Cookie"] and "SameSite=Strict" in r.headers["Set-Cookie"]
    assert c.get("/api/access", environ_base=env).get_json()["master"] is True
    assert c.post("/api/wifi/forget", headers=H, environ_base=env).status_code != 401
    c.post("/api/access/lock", headers=H, environ_base=env)
    assert c.post("/api/wifi/forget", headers=H, environ_base=env).status_code == 401


def test_open_writes_need_no_pin(app, monkeypatch):
    monkeypatch.setattr(station_pin, "is_set", lambda *a: True)
    c = app.test_client()
    r = c.post("/api/net-log", json={}, headers=H, environ_base={"REMOTE_ADDR": "192.168.1.20"})
    assert r.status_code != 401


def test_a_wait_is_said_with_its_seconds(app, monkeypatch):
    monkeypatch.setattr(station_pin, "is_set", lambda *a: True)
    monkeypatch.setattr(access, "check_pin", lambda pin: ("wait", 60))
    r = app.test_client().post("/api/access/unlock", json={"pin": "246813"}, headers=H)
    assert r.status_code == 429 and "60" in r.get_json()["error"]


def test_approved_is_a_device_the_stations_screen_or_the_master():
    s = access.Sessions(clock=lambda: 0)
    assert access.allowed(access.APPROVED, "192.168.1.20", None, sessions=s, device="Tablet") is None
    assert access.allowed(access.APPROVED, "127.0.0.1", None, sessions=s) is None
    assert access.allowed(access.APPROVED, "192.168.1.20", s.new(), sessions=s) is None
    assert access.allowed(access.APPROVED, "192.168.1.20", None, sessions=s) == access.NEEDS_DEVICE


def test_the_device_list_is_the_masters_even_to_read():
    assert access.level("GET", "/api/access/requests") == access.MASTER
    assert access.level("GET", "/api/access") == access.OPEN


def test_a_device_asks_the_master_approves_and_it_may_transmit(app, monkeypatch, tmp_path):
    from oasis.common import station_access
    monkeypatch.setattr(station_access, "path", lambda data_dir=None: tmp_path / "access" / "devices.db")
    monkeypatch.setattr(station_pin, "is_set", lambda *a: True)
    monkeypatch.setattr(access, "check_pin", lambda pin: ("ok", 0))
    events = []
    monkeypatch.setattr(api_access, "_event", lambda topic, **kw: events.append((topic, kw)))
    monkeypatch.setattr(features, "installed_now", lambda: {"winlink"})
    phone, master = app.test_client(), app.test_client()
    net = {"REMOTE_ADDR": "192.168.1.20"}
    r = phone.post("/api/winlink/audio/test-transmit", headers=H, environ_base=net)
    if r.status_code == 404:                          # winlink not installed here: a core approved route instead
        pytest.skip("no approved route installed in this tree")
    assert r.status_code == 403 and r.get_json()["code"] == "access.needs_device"
    code = phone.post("/api/access/request", json={"name": "Tablet  one"}, headers=H, environ_base=net).get_json()["code"]
    assert phone.get("/api/access", environ_base=net).get_json()["request"] == {"code": code, "state": "pending"}
    assert master.get("/api/access/requests", environ_base=net).status_code == 401           # the PIN first
    master.post("/api/access/unlock", json={"pin": "246813"}, headers=H, environ_base=net)
    waiting = master.get("/api/access/requests", environ_base=net).get_json()["requests"]
    assert [(w["name"], w["code"]) for w in waiting] == [("Tablet one", code)]
    master.post(f"/api/access/requests/{waiting[0]['id']}/approve", headers=H, environ_base=net)
    assert phone.get("/api/access", environ_base=net).get_json()["device"] == {"name": "Tablet one"}
    assert phone.post("/api/winlink/audio/test-transmit", headers=H, environ_base=net).status_code != 403
    master.delete("/api/access/devices", headers=H, environ_base=net)
    assert phone.post("/api/winlink/audio/test-transmit", headers=H, environ_base=net).status_code == 403
    assert [t for t, _ in events] == ["access.refused", "access.device_requested", "access.unlocked",
                                      "access.device_approved", "access.devices_deleted", "access.refused"]
