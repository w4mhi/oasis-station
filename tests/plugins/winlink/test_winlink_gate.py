"""Pat's gate (plugins/winlink/gate.py): the only door to Pat from the network.
A fake Pat on loopback; the gate in front of it."""
import asyncio
import sys

from oasis.plugins.winlink import gate


def test_a_request_goes_on_with_connection_close_and_its_hop_headers_dropped():
    line, headers = gate.parse(b"GET /api/status HTTP/1.1\r\nHost: pi:8082\r\nConnection: keep-alive\r\nKeep-Alive: 5")
    out = gate.passed(line, headers).decode()
    assert out == "GET /api/status HTTP/1.1\r\nHost: pi:8082\r\nConnection: close\r\n\r\n"


def test_a_websocket_upgrade_goes_on_untouched():
    head = b"GET /ws HTTP/1.1\r\nHost: pi:8082\r\nConnection: Upgrade\r\nUpgrade: websocket\r\nSec-WebSocket-Key: abc"
    assert gate.passed(*gate.parse(head)) == head + b"\r\n\r\n"


def test_a_bad_head_is_refused():
    assert gate.parse(b"GET /") is None
    assert gate.parse(b"GET / HTTP/1.1\r\nno colon here") is None
    assert gate.parse(b"\x16\x03\x01 tls") is None


async def _fake_pat(seen, websocket=False):
    async def answer(reader, writer):
        head = await reader.readuntil(b"\r\n\r\n")
        seen.append(head)
        if websocket:
            writer.write(b"HTTP/1.1 101 Switching Protocols\r\n\r\n")
            writer.write(await reader.readexactly(4))       # echo one frame's bytes
            await writer.drain()
            writer.close()
            return
        length = next((int(v) for n, v in (h.split(b":", 1) for h in head.split(b"\r\n")[1:] if b":" in h)
                       if n.strip().lower() == b"content-length"), 0)
        body = await reader.readexactly(length) if length else b""
        seen.append(body)
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
        await writer.drain()
        writer.close()
    return await asyncio.start_server(answer, "127.0.0.1", 0)


async def _through(request, websocket=False, pat_up=True):
    seen = []
    pat = await _fake_pat(seen, websocket)
    upstream = ("127.0.0.1", pat.sockets[0].getsockname()[1])
    if not pat_up:
        pat.close()
        await pat.wait_closed()
    front = await asyncio.start_server(lambda r, w: gate.handle(r, w, upstream, check=lambda *a: (None, None)),
                                       "127.0.0.1", 0, limit=gate.HEAD_MAX)
    reader, writer = await asyncio.open_connection("127.0.0.1", front.sockets[0].getsockname()[1])
    writer.write(request)
    await writer.drain()
    answer = await asyncio.wait_for(reader.read(), 5)
    writer.close()
    front.close()
    pat.close()
    return answer, seen


def test_a_post_and_its_body_reach_pat_and_pats_answer_comes_back():
    body = b'{"to":"N0CALL"}'
    answer, seen = asyncio.run(_through(b"POST /api/mailbox/out HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n%s"
                                        % (len(body), body)))
    assert answer.endswith(b"\r\n\r\nok") and seen[1] == body
    assert b"Connection: close" in seen[0]


def test_a_websocket_is_piped_both_ways():
    answer, seen = asyncio.run(_through(b"GET /ws HTTP/1.1\r\nHost: x\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n\r\nping",
                                        websocket=True))
    assert answer.startswith(b"HTTP/1.1 101") and answer.endswith(b"ping")
    assert b"Connection: Upgrade" in seen[0]


def test_pat_down_is_a_502_and_garbage_a_400():
    answer, _ = asyncio.run(_through(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n", pat_up=False))
    assert answer.startswith(b"HTTP/1.1 502")
    answer, _ = asyncio.run(_through(b"NOT HTTP\r\n\r\n"))
    assert answer.startswith(b"HTTP/1.1 400")


def test_pat_ending_ends_the_gate_with_its_code():
    pat = __import__("subprocess").Popen([sys.executable, "-c", "import sys; sys.exit(3)"])
    assert asyncio.run(gate.serve(pat, port=0)) == 3


# -- who may (station access, step 4) ----------------------------------------------

def test_levels_a_connect_is_a_get_and_still_needs_a_device():
    assert gate.level("GET", "/api/connect?url=ax25:///N0CALL-10") == gate.APPROVED
    assert gate.level("GET", "/api/mailbox/in") == gate.OPEN
    assert gate.level("POST", "/api/mailbox/out") == gate.OPEN                 # composing
    assert gate.level("POST", "/api/disconnect") == gate.OPEN
    assert gate.level("DELETE", "/api/mailbox/in/MID1") == gate.APPROVED
    assert gate.level("POST", "/api/posreport") == gate.APPROVED
    assert gate.level("PUT", "/api/config") == gate.MASTER


def test_who_may_the_station_screen_a_device_or_the_master():
    yes, no = (lambda s: "Tablet" if s == "dev" else None), (lambda t: t == "boss")
    jar = lambda **kw: {k: v for k, v in kw.items()}
    assert gate.allowed(gate.APPROVED, "127.0.0.1", {}, yes, no)[0] is None
    assert gate.allowed(gate.APPROVED, "192.168.1.20", jar(oasis_device="dev"), yes, no) == (None, "Tablet")
    why, by = gate.allowed(gate.APPROVED, "192.168.1.20", jar(oasis_master="boss"), yes, no)
    assert why is None and "192.168.1.20" in by
    assert gate.allowed(gate.APPROVED, "192.168.1.20", jar(oasis_device="x"), yes, no) == ("access.needs_device", None)
    assert gate.allowed(gate.MASTER, "192.168.1.20", jar(oasis_device="dev"), yes, no) == ("access.needs_pin", None)
    assert gate.allowed(gate.OPEN, "192.168.1.20", {}, yes, no) == (None, None)


def test_a_connects_station_and_frequency_from_pats_url():
    assert gate.connect_target("/api/connect?url=ax25%3A%2F%2F%2FN0CALL-10%3Ffreq%3D144920") == ("N0CALL-10", 144920000)
    assert gate.connect_target("/api/connect?url=telnet://N0CALL:secret@cms.example:8772/wl2k") == ("WL2K", None)              # Pat's name for the CMS, as its sessions say


def test_cookies_are_read_from_the_head():
    assert gate.cookies([("Host", "x"), ("Cookie", "oasis_device=abc; other=1")]) == {"oasis_device": "abc", "other": "1"}


def test_a_refused_connect_never_reaches_pat():
    async def run():
        seen = []
        pat = await _fake_pat(seen)
        upstream = ("127.0.0.1", pat.sockets[0].getsockname()[1])
        front = await asyncio.start_server(
            lambda r, w: gate.handle(r, w, upstream, check=lambda lvl, peer, jar: ("access.needs_device", None) if lvl != "open" else (None, None)),
            "127.0.0.1", 0, limit=gate.HEAD_MAX)
        reader, writer = await asyncio.open_connection("127.0.0.1", front.sockets[0].getsockname()[1])
        writer.write(b"GET /api/connect?url=ax25:///N0CALL-10 HTTP/1.1\r\nHost: x\r\n\r\n")
        await writer.drain()
        answer = await asyncio.wait_for(reader.read(), 5)
        writer.close()
        front.close()
        pat.close()
        return answer, seen
    answer, seen = asyncio.run(run())
    assert answer.startswith(b"HTTP/1.1 403") and b'"access.needs_device"' in answer and seen == []


def test_on_a_shared_radio_a_connect_without_its_frequency_never_reaches_pat(monkeypatch):
    asked = []
    monkeypatch.setattr(gate.shared, "where", lambda: "hybrid")
    monkeypatch.setattr(gate.shared, "ready", lambda path, hz: asked.append(hz) or ("error.winlink.needs_frequency" if hz is None else None))
    answer, seen = asyncio.run(_through(b"GET /api/connect?url=ax25%3A%2F%2F%2FN0CALL-10 HTTP/1.1\r\nHost: pi\r\n\r\n"))
    assert answer.startswith(b"HTTP/1.1 409 ") and b"winlink.needs_frequency" in answer and seen == [] and asked == [None]
    answer, seen = asyncio.run(_through(b"POST /api/qsy HTTP/1.1\r\nHost: pi\r\nContent-Length: 2\r\n\r\n{}"))
    assert answer.startswith(b"HTTP/1.1 200 ") and seen == []            # the radio moves at the CONNECT, not while typing


def test_in_kiss_mode_pat_is_never_asked_to_tune(monkeypatch):
    # .46, 2026-12-23: "QSY failed: unable to get rig frequency", from a frequency Pat's dialog remembered.
    monkeypatch.setattr(gate.shared, "where", lambda: "kiss")
    monkeypatch.setattr(gate.shared, "lent", lambda: False)
    said = []
    monkeypatch.setattr(gate.connects, "record", lambda *a: said.append(a))
    answer, seen = asyncio.run(_through(b"POST /api/qsy HTTP/1.1\r\nHost: pi\r\nContent-Length: 2\r\n\r\n{}"))
    assert answer.startswith(b"HTTP/1.1 503 ") and seen == []
    answer, seen = asyncio.run(_through(
        b"GET /api/connect?url=ax25%2Blinux%3A%2F%2F%2FN0CALL-10%3Ffreq%3D144920 HTTP/1.1\r\nHost: pi\r\n\r\n"))
    assert answer.startswith(b"HTTP/1.1 200 ")
    assert seen[0].startswith(b"GET /api/connect?url=ax25%2Blinux%3A%2F%2F%2FN0CALL-10 HTTP/1.1\r\n")
    assert said[0][1:3] == ("N0CALL-10", None)                          # not known here: set on the radio
