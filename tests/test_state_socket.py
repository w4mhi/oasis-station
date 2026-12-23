"""oasis-state's local socket, end to end: a real server on a temporary socket,
real clients through oasis.state.client (as oasis-web and oasis-detect use it)."""
import asyncio
import json
import shutil
import socket
import tempfile
import threading
import time

import pytest

from oasis.common import db
from oasis.state import client
from oasis.state.core import State
from oasis.state.server import Server

RTL = {"kind": "rtl-sdr", "identity": "00000042", "info": {"usb_port": "3-2"}}


@pytest.fixture
def server(tmp_path):
    # AF_UNIX paths are limited to ~100 bytes; pytest's tmp_path on macOS is longer.
    short = tempfile.mkdtemp(prefix="oasis-", dir="/tmp")
    path = f"{short}/state.sock"
    loop = asyncio.new_event_loop()
    holder = {"loop": loop}

    def run():
        asyncio.set_event_loop(loop)
        holder["conn"] = db.connect(tmp_path / "state.db")
        holder["server"] = loop.run_until_complete(Server(State(holder["conn"]), path).start())
        holder["ready"] = True
        loop.run_forever()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    while not holder.get("ready"):
        time.sleep(0.01)
    yield path, holder
    asyncio.run_coroutine_threadsafe(holder["server"].close(), loop).result(timeout=5)
    loop.call_soon_threadsafe(loop.stop)
    thread.join(timeout=5)
    loop.close()
    shutil.rmtree(short, ignore_errors=True)


class Listener:
    """A subscriber reading event lines with a timeout."""

    def __init__(self, path, patterns=("*",)):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.connect(path)
        self.sock.settimeout(2)
        self.f = self.sock.makefile("rwb")
        self.f.write((json.dumps({"subscribe": list(patterns)}) + "\n").encode())
        self.f.flush()

    def next(self):
        return json.loads(self.f.readline())

    def until(self, topic):
        while True:
            msg = self.next()
            if msg.get("event", {}).get("topic") == topic:
                return msg["event"]


def wait_for(check, timeout=2):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.02)
    return False


def test_a_call_is_answered(server):
    path, _ = server
    assert client.call("devices", path=path) == []


def test_a_refused_call_carries_code_and_values(server):
    path, _ = server
    with pytest.raises(client.StateRefused) as e:
        client.call("reboot", path=path)
    assert e.value.code == "state.unknown_call" and e.value.values == {"name": "reboot"}


def test_no_server_is_unavailable(tmp_path):
    with pytest.raises(client.StateUnavailable):
        client.call("devices", path="/tmp/oasis-no-such.sock")


def test_a_publisher_snapshot_becomes_devices(server):
    path, _ = server
    pub = client.Publisher("oasis-detect", path)
    assert pub.connect()
    assert pub.send("hardware.detect", {"event": "snapshot", "present": [RTL]})
    assert wait_for(lambda: client.call("devices", path=path))
    dev = client.call("devices", path=path)[0]
    assert (dev["id"], dev["present"], dev["live"]["usb_port"]) == ("rtl-sdr-00000042", True, "3-2")
    pub.close()


def test_a_subscriber_gets_retained_values_first_then_live_events(server):
    path, _ = server
    listener = Listener(path, ["hardware.*", "state.*"])
    first = {listener.next()["event"]["topic"] for _ in range(3)}
    assert first == {"hardware.devices", "hardware.services", "state.clients"}
    pub = client.Publisher("oasis-detect", path)
    pub.connect()
    pub.send("hardware.detect", {"event": "snapshot", "present": []})
    pub.send("hardware.detect", {"event": "present", **RTL})
    ev = listener.until("hardware.present")
    assert ev["data"]["device"] == "rtl-sdr-00000042" and ev["source"] == "oasis-detect"
    pub.close()


def test_a_detector_that_disconnects_makes_presence_unknown(server):
    path, _ = server
    listener = Listener(path, ["state.client"])
    pub = client.Publisher("oasis-detect", path)
    pub.connect()
    pub.send("hardware.detect", {"event": "snapshot", "present": [RTL]})
    assert listener.until("state.client")["data"] == {"name": "oasis-detect", "connected": True}
    pub.close()
    assert listener.until("state.client")["data"] == {"name": "oasis-detect", "connected": False}
    assert client.call("devices", path=path)[0]["present"] is None


def test_a_bad_line_is_answered_and_the_connection_stays(server):
    path, _ = server
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.connect(path)
    s.settimeout(2)
    f = s.makefile("rwb")
    for line in (b"not json\n", b"[1, 2]\n", b'{"publish": "hardware.devices", "data": {}}\n', b'{"what": 1}\n'):
        f.write(line)
        f.flush()
        assert "error" in json.loads(f.readline())
    f.write(b'{"call": "devices", "id": 9}\n')
    f.flush()
    assert json.loads(f.readline()) == {"reply": 9, "ok": True, "result": []}
    s.close()


def test_the_history_is_in_state_db(server, tmp_path):
    path, _ = server
    pub = client.Publisher("oasis-detect", path)
    pub.connect()
    pub.send("hardware.detect", {"event": "snapshot", "present": []})
    pub.send("hardware.detect", {"event": "present", **RTL})
    pub.send("hardware.detect", {"event": "absent", "kind": "rtl-sdr", "identity": "00000042"})
    conn = db.connect(tmp_path / "state.db")
    assert wait_for(lambda: conn.execute(
        "SELECT count(*) FROM event WHERE topic IN ('hardware.present', 'hardware.absent')").fetchone()[0] == 2)
    conn.close()
    pub.close()


def test_a_publisher_backs_off_while_oasis_state_is_down(server):
    path, _ = server
    pub = client.Publisher("oasis-detect", "/tmp/oasis-no-such.sock")
    assert not pub.connect() and not pub.due()          # 1 s before the next try
    assert pub.send("hardware.detect", {"event": "snapshot", "present": []}) is False
    pub.path, pub.next_try = path, 0                     # oasis-state is back
    assert pub.due() and pub.connect() and pub.failures == 0
    pub.close()


def test_a_one_off_call_is_not_logged_as_a_client(server, tmp_path):
    path, _ = server
    listener = Listener(path, ["state.client", "hardware.*"])
    pub = client.Publisher("oasis-detect", path)
    pub.connect()
    pub.send("hardware.detect", {"event": "snapshot", "present": [RTL]})
    listener.until("state.client")
    client.call("assign", {"device": "rtl-sdr-00000042", "port": "rx", "route": ["adsb"]}, path=path)
    ev = listener.until("hardware.assigned")
    assert ev["source"] == "oasis-web"
    conn = db.connect(tmp_path / "state.db")
    names = [r[0] for r in conn.execute("SELECT data FROM event WHERE topic = 'state.client'")]
    conn.close()
    assert all("oasis-web" not in n for n in names)
    pub.close()


def test_a_publisher_notices_oasis_state_going_away_without_sending(server):
    path, holder = server
    pub = client.Publisher("oasis-detect", path)
    assert pub.connect()
    import select as _select
    assert wait_for(lambda: "oasis-detect" in holder["server"].state.clients)
    # oasis-state stops: its connections close.
    loop = holder["server"].servers[0].get_loop()
    asyncio.run_coroutine_threadsafe(holder["server"].close(), loop).result(timeout=5)
    ready, _, _ = _select.select([pub.sock], [], [], 2)
    assert ready, "the publisher's socket should become readable when oasis-state goes"
    assert pub.read() is True
    assert not pub.connected and 0 < pub.wait() <= 1


def test_a_provided_call_is_forwarded_and_answered(server):
    path, _ = server
    with pytest.raises(client.StateRefused) as e:
        client.call("bluetooth.scan", path=path)
    assert e.value.code == "state.no_provider"           # refused, never left waiting

    def handle(call, args, source):
        if args.get("mac") == "bad":
            raise client.Refused("bluetooth.bad_mac", mac="bad")
        return {"call": call, "source": source}
    pub = client.Publisher("oasis-detect", path, provides=["bluetooth.scan", "bluetooth.pair"], on_request=handle)
    assert pub.connect()
    stop = threading.Event()

    def loop():
        import select
        while not stop.is_set() and pub.connected:
            if select.select([pub.sock], [], [], 0.05)[0]:
                pub.read()
    t = threading.Thread(target=loop, daemon=True)
    t.start()
    try:
        assert wait_for(lambda: _answers(path))
        assert client.call("bluetooth.scan", path=path) == {"call": "bluetooth.scan", "source": "oasis-web"}
        with pytest.raises(client.StateRefused) as e:
            client.call("bluetooth.pair", {"mac": "bad"}, path=path)
        assert e.value.code == "bluetooth.bad_mac"
    finally:
        stop.set()
        t.join(2)


def _answers(path):
    try:
        client.call("bluetooth.scan", path=path)
        return True
    except client.StateRefused:
        return False


def test_a_provider_publishes_and_its_activity_ends_with_it(server):
    path, _ = server
    pub = client.Publisher("oasis-detect", path, provides=["bluetooth.pair"])
    assert pub.connect()
    listener = Listener(path, ["bluetooth.*"])
    assert pub.send("bluetooth.pairing", {"mac": "90:CE:B8:D7:A4:EB", "stage": "asking", "prompt": "confirm"})
    assert listener.until("bluetooth.pairing")["data"]["stage"] == "asking"
    assert pub.send("bluetooth.pair_failed", {"mac": "90:CE:B8:D7:A4:EB", "reason": "auth_failed"}, "warning")
    assert listener.until("bluetooth.pair_failed")["level"] == "warning"
    pub.close()
    assert listener.until("bluetooth.pairing")["data"] == {}     # nobody is pairing any more


def test_a_client_leaving_ends_only_its_own_activity(server):
    path, _ = server
    detect = client.Publisher("oasis-detect", path, provides=["bluetooth.pair"])
    other = client.Publisher("oasis-other", path, provides=["bluetooth.scan"])
    assert detect.connect() and other.connect()
    listener = Listener(path, ["bluetooth.*"])
    assert detect.send("bluetooth.pairing", {"mac": "90:CE:B8:D7:A4:EB", "stage": "asking"})
    assert listener.until("bluetooth.pairing")["data"]["stage"] == "asking"
    other.close()                                    # it published nothing: the pairing is still going on
    detect.send("bluetooth.scan", {"scanning": True})
    between = []
    while (msg := listener.next()).get("event", {}).get("topic") != "bluetooth.scan":
        between.append(msg.get("event", {}).get("topic"))
    assert "bluetooth.pairing" not in between
    detect.close()
    assert listener.until("bluetooth.pairing")["data"] == {}


def test_only_a_named_client_publishes_provided_topics(server):
    path, _ = server
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.connect(path)
    f = sock.makefile("rwb")
    f.write(b'{"publish": "bluetooth.pairing", "data": {"stage": "done"}}\n')
    f.flush()
    sock.settimeout(2)
    assert "error" in json.loads(f.readline())
    sock.close()


def test_a_one_off_publish_naming_its_source_is_relayed_and_logs_no_client(server):
    # A route says one thing (satellites.settings on a save): no hello, so no connect/disconnect lines.
    path, _ = server
    listener = Listener(path, ["bluetooth.*", "state.client"])
    assert client.publish("bluetooth.pairing", {"stage": "done"}, source="oasis-web", path=path)
    before = []
    while (env := listener.next().get("event", {})).get("topic") != "bluetooth.pairing":
        before.append(env.get("topic"))
    assert env["data"] == {"stage": "done"} and env["source"] == "oasis-web"
    assert "state.client" not in before


def test_the_detector_learns_the_installed_plugins_on_connect(server):
    path, _ = server
    seen = []
    pub = client.Publisher("oasis-detect", path, subscribe=["state.plugins"], on_event=seen.append)
    assert pub.connect()
    import select
    end = time.monotonic() + 2
    while not seen and time.monotonic() < end:
        if select.select([pub.sock], [], [], 0.05)[0]:
            pub.read()
    assert seen and seen[0]["topic"] == "state.plugins" and seen[0]["data"] == {"installed": []}
    client.call("plugins.reload", path=path)
    pub.close()


def test_a_locked_database_costs_a_history_line_not_the_connection(server, tmp_path):
    path, holder = server
    other = Listener(path, ["state.client"])
    me = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    me.connect(path)
    me.settimeout(5)
    f = me.makefile("rwb")
    say = lambda doc: (f.write((json.dumps(doc) + "\n").encode()), f.flush())  # noqa: E731
    say({"call": "nothing", "id": 1})
    assert json.loads(f.readline())["ok"] is False
    done = threading.Event()                                   # on the server's thread: SQLite insists
    holder["loop"].call_soon_threadsafe(lambda: (holder["conn"].execute("PRAGMA busy_timeout = 20"), done.set()))
    assert done.wait(2)
    lock = db.connect(tmp_path / "state.db")
    lock.execute("BEGIN IMMEDIATE")
    try:
        say({"hello": "locked-out"})
        while other.until("state.client")["data"]["name"] != "locked-out":       # live all the same
            pass
        say({"call": "set_intent", "id": 2, "args": {"service": "aprs", "running": False}})
        said = json.loads(f.readline())
        assert said["reply"] == 2 and said["code"] == "state.database"           # answered, and still connected
    finally:
        lock.execute("ROLLBACK")
        lock.close()
    say({"call": "nothing", "id": 3})
    assert json.loads(f.readline())["reply"] == 3
    me.close()
