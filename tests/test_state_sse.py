"""The browser door: SSE from a real oasis-state on a free port."""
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
    short = tempfile.mkdtemp(prefix="oasis-", dir="/tmp")
    path = f"{short}/state.sock"
    loop = asyncio.new_event_loop()
    holder = {}

    def run():
        asyncio.set_event_loop(loop)
        holder["conn"] = db.connect(tmp_path / "state.db")
        holder["server"] = loop.run_until_complete(
            Server(State(holder["conn"]), path, http_host="127.0.0.1", http_port=0).start())
        holder["ready"] = True
        loop.run_forever()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    while not holder.get("ready"):
        time.sleep(0.01)
    yield path, holder["server"].http_bound, holder
    asyncio.run_coroutine_threadsafe(holder["server"].close(), loop).result(timeout=5)
    loop.call_soon_threadsafe(loop.stop)
    thread.join(timeout=5)
    loop.close()
    shutil.rmtree(short, ignore_errors=True)


class Stream:
    def __init__(self, port, query=""):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=3)
        self.sock.sendall(f"GET /events{query} HTTP/1.1\r\nHost: x\r\n\r\n".encode())
        self.f = self.sock.makefile("rb")
        self.head = []
        while (line := self.f.readline()) not in (b"\r\n", b""):
            self.head.append(line.decode().strip())

    def message(self):
        data = None
        while True:
            line = self.f.readline()
            if not line:
                raise EOFError
            line = line.decode().rstrip("\n")
            if line.startswith("data: "):
                data = json.loads(line[6:])
            elif line == "" and data is not None:
                return data

    def until(self, topic):
        while True:
            env = self.message()
            if env["topic"] == topic:
                return env

    def close(self):
        # The makefile holds the socket open: close both, or the server never sees EOF.
        self.f.close()
        self.sock.close()


def test_the_stream_is_sse_with_open_cors(server):
    _, port, _ = server
    s = Stream(port)
    assert s.head[0] == "HTTP/1.1 200 OK"
    assert "Content-Type: text/event-stream" in s.head
    assert "Access-Control-Allow-Origin: *" in s.head
    s.close()


def test_retained_first_then_live(server):
    path, port, _ = server
    s = Stream(port, "?topics=hardware,state")
    first = {s.message()["topic"] for _ in range(3)}
    assert first == {"hardware.devices", "hardware.services", "state.clients"}
    pub = client.Publisher("oasis-detect", path)
    pub.connect()
    pub.send("hardware.detect", {"event": "snapshot", "present": []})
    pub.send("hardware.detect", {"event": "present", **RTL})
    assert s.until("hardware.present")["data"]["device"] == "rtl-sdr-00000042"
    pub.close()
    s.close()


def test_two_browsers_both_hear_it_and_are_counted(server):
    path, port, holder = server
    a, b = Stream(port), Stream(port)
    assert b.until("state.clients")["data"]["browsers"] == 2
    pub = client.Publisher("oasis-detect", path)
    pub.connect()
    pub.send("hardware.detect", {"event": "snapshot", "present": []})
    pub.send("hardware.detect", {"event": "present", **RTL})
    assert a.until("hardware.present")["data"]["device"] == b.until("hardware.present")["data"]["device"]
    a.close()
    assert b.until("state.clients")["data"]["browsers"] == 1
    pub.close()
    b.close()


def test_a_topic_filter_holds(server):
    path, port, _ = server
    s = Stream(port, "?topics=state")
    pub = client.Publisher("oasis-detect", path)
    pub.connect()
    pub.send("hardware.detect", {"event": "snapshot", "present": []})
    pub.close()
    seen = [s.message()["topic"] for _ in range(4)]
    assert all(t.startswith("state.") for t in seen)
    s.close()


def test_health_and_not_found(server):
    _, port, _ = server
    for path, status in (("/health", b"200"), ("/nope", b"404")):
        sock = socket.create_connection(("127.0.0.1", port), timeout=3)
        sock.sendall(f"GET {path} HTTP/1.1\r\nHost: x\r\n\r\n".encode())
        assert status in sock.recv(4096).split(b"\r\n", 1)[0]
        sock.close()


def test_a_new_browser_gets_each_retained_value_once(server):
    _, port, _ = server
    s = Stream(port)
    first = [s.message() for _ in range(4)]
    assert sorted(e["topic"] for e in first) == ["hardware.devices", "hardware.services", "state.clients", "state.plugins"]
    s.sock.settimeout(0.5)
    with pytest.raises((socket.timeout, TimeoutError)):
        s.message()                       # nothing more: no second state.clients
    s.close()


@pytest.fixture
def sampled(tmp_path):
    """A server with a fake sampler that counts how often it is asked."""
    short = tempfile.mkdtemp(prefix="oasis-", dir="/tmp")
    loop = asyncio.new_event_loop()
    holder = {"calls": 0}

    def sampler(installed):
        holder["calls"] += 1
        holder["installed"] = installed
        return {"system": {"cpu_pct": 12.5}, "core": {}, "services": {}, "n": holder["calls"]}

    def run():
        asyncio.set_event_loop(loop)
        holder["conn"] = db.connect(tmp_path / "state.db")
        db.record_installed(holder["conn"], "webssh", "2.27.2")     # a base component, not a plugin
        holder["server"] = loop.run_until_complete(
            Server(State(holder["conn"]), f"{short}/state.sock", http_host="127.0.0.1", http_port=0,
                   sampler=sampler, sample_s=0.2).start())
        holder["ready"] = True
        loop.run_forever()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    while not holder.get("ready"):
        time.sleep(0.01)
    yield holder["server"].http_bound, holder
    asyncio.run_coroutine_threadsafe(holder["server"].close(), loop).result(timeout=5)
    loop.call_soon_threadsafe(loop.stop)
    thread.join(timeout=5)
    loop.close()
    shutil.rmtree(short, ignore_errors=True)


def test_the_masthead_is_sampled_once_for_everyone_and_only_while_watched(sampled):
    port, holder = sampled
    time.sleep(0.5)
    assert holder["calls"] == 0                         # nobody is looking: no work
    a = Stream(port)
    first = a.until("system.status")                    # at once, not after a period
    assert first["data"]["system"]["cpu_pct"] == 12.5 and first["retained"] is True
    assert "webssh" in holder["installed"]               # the whole ledger, not plugins only
    b = Stream(port)
    assert b.until("system.status")["topic"] == "system.status"   # the late page gets the retained one
    time.sleep(0.5)
    ticks = holder["calls"]
    assert 2 <= ticks <= 8                              # one sampler for both pages, every 0.2 s
    a.close()
    b.close()
    time.sleep(0.6)
    settled = holder["calls"]
    time.sleep(0.6)
    assert holder["calls"] == settled                   # both gone: sampling stops


# -- DIAG's FOLLOW ------------------------------------------------------------------

def _entry(unit, msg, t=1_760_000_000_000_000):
    return json.dumps({"_SYSTEMD_UNIT": unit, "MESSAGE": msg, "PRIORITY": "6", "__REALTIME_TIMESTAMP": str(t)})


class Follow(Stream):
    def __init__(self, port, query):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=3)
        self.sock.sendall(f"GET /journal{query} HTTP/1.1\r\nHost: x\r\n\r\n".encode())
        self.f = self.sock.makefile("rb")
        self.head = []
        while (line := self.f.readline()) not in (b"\r\n", b""):
            self.head.append(line.decode().strip())


@pytest.fixture
def followed(server, monkeypatch):
    """A server that follows `pat` with a stand-in for journalctl."""
    from oasis.state import journal
    _, port, holder = server
    holder["server"].followed = lambda key, unit=None: ["pat.service"] if key == "winlink" else None
    script = "; ".join(f"echo '{line}'" for line in (
        _entry("pat.service", "listening"), "not json", _entry("other.service", "not ours"),
        _entry("pat.service", "password = hunter2"))) + "; exec sleep 30"
    monkeypatch.setattr(journal, "command", lambda units: ["sh", "-c", script])
    return port, holder["server"]


def test_follow_sends_the_units_lines_masked(followed):
    port, _ = followed
    s = Follow(port, "?key=winlink")
    assert s.head[0] == "HTTP/1.1 200 OK" and "Content-Type: text/event-stream" in s.head
    first, second = s.message(), s.message()
    assert (first["unit"], first["msg"]) == ("pat.service", "listening")
    assert second["msg"].startswith("password = ") and "hunter2" not in second["msg"]
    s.close()


def test_follow_ends_its_process_when_the_browser_goes(followed):
    port, srv = followed
    s = Follow(port, "?key=winlink")
    s.message()
    assert srv.followers == 1
    s.close()
    deadline = time.time() + 3
    while srv.followers and time.time() < deadline:
        time.sleep(0.02)
    assert srv.followers == 0


def test_follow_refuses_a_row_that_is_not_there(followed):
    port, _ = followed
    assert Follow(port, "?key=nothing").head[0] == "HTTP/1.1 404 Not Found"


def test_follow_refuses_one_more_than_it_allows(followed):
    from oasis.state import journal
    port, _ = followed
    held = [Follow(port, "?key=winlink") for _ in range(journal.MAX_FOLLOWERS)]
    for s in held:
        s.message()
    assert Follow(port, "?key=winlink").head[0] == "HTTP/1.1 503 Service Unavailable"
    for s in held:
        s.close()


def test_a_bus_with_no_services_follows_nothing(server):
    _, port, _ = server
    assert Follow(port, "?key=core:web").head[0] == "HTTP/1.1 404 Not Found"
