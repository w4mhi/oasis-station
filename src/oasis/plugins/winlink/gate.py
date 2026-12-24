"""Pat's gate: pat.service's main process. It starts Pat on loopback
(config.PAT_PORT) and takes Pat's public port (config.PORT) in front of it, so
nothing on the network reaches Pat but through here (station access, step 1,
2026-10-22: Pat has no login, and anyone on the hotspot could connect).

Each connection carries one request: its head is read, passed on with
`Connection: close`, and the rest piped as it is; the browser opens the next.
A websocket upgrade (Pat's live status) is passed untouched and piped both ways.

Who may (station access, step 4; level() below): reading, composing and
disconnecting are open; a connect (it keys the radio) and any other write need
an approved device, the station's own screen or a master session; Pat's config
needs the master. The browser's oasis cookies come along (same host, another
port): a device is checked in data/access/ (read only), a master session by
asking oasis-web.

Pat ending ends the gate, and the gate ending stops Pat: one unit, one life.

    python3 -m oasis.plugins.winlink.gate /usr/bin/pat http
"""
import asyncio
import http.cookies
import ipaddress
import json
import signal
import subprocess
import sys
import urllib.parse
import urllib.request

from oasis.common import station_access, texts
from oasis.plugins.winlink import config, connects, sessions, shared

HEAD_MAX = 64 * 1024
HEAD_TIMEOUT_S = 30
CHUNK = 64 * 1024
HOP = {"connection", "keep-alive", "proxy-connection"}
BAD = b"HTTP/1.1 400 Bad Request\r\nConnection: close\r\nContent-Length: 0\r\n\r\n"
DOWN = b"HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\nContent-Length: 0\r\n\r\n"
NOT_YET = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\nContent-Length: 2\r\n\r\n{}"
NO_RIG = b"HTTP/1.1 503 Service Unavailable\r\nConnection: close\r\nContent-Length: 0\r\n\r\n"
OPEN, APPROVED, MASTER = "open", "approved", "master"
WEB_ACCESS = "http://127.0.0.1:8083/api/access"       # oasis-web: whether a cookie holds a master session
DEVICE_COOKIE, MASTER_COOKIE = "oasis_device", "oasis_master"     # server/access.py's names


def level(method, path):
    """A Pat request's level: Pat's connect is a GET, so the path decides first."""
    path = path.split("?", 1)[0]
    if path.startswith("/api/connect"):
        return APPROVED
    if path.startswith("/api/config") and method != "GET":
        return MASTER
    if method in ("GET", "HEAD", "OPTIONS") or path.startswith("/api/disconnect"):
        return OPEN
    if method == "POST" and path == "/api/mailbox/out":
        return OPEN                                         # composing (decided 2026-10-22)
    return APPROVED


def cookies(headers):
    jar = http.cookies.SimpleCookie()
    for name, value in headers:
        if name.lower() == "cookie":
            try:
                jar.load(value)
            except http.cookies.CookieError:
                pass
    return {k: m.value for k, m in jar.items()}


def _loopback(peer):
    try:
        return ipaddress.ip_address(peer).is_loopback
    except ValueError:
        return False


def _master(token):
    if not token:
        return False
    req = urllib.request.Request(WEB_ACCESS, headers={"Cookie": f"{MASTER_COOKIE}={token}"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return bool(json.load(r).get("master"))
    except (OSError, ValueError):
        return False


def allowed(lvl, peer, jar, approved=station_access.approved, master=_master):
    """(None, who) when the request may go on, else (the refusal's code, None).
    who: the approved device's name, the station's screen, or the master's
    address, in the station's language (a connect's event)."""
    if lvl == OPEN:
        return None, None
    if _loopback(peer):
        return None, texts.render("access.by.station")
    name = approved(jar.get(DEVICE_COOKIE)) if lvl == APPROVED else None
    if name:
        return None, name
    if master(jar.get(MASTER_COOKIE)):
        return None, texts.render("access.by.master", address=peer)
    return ("access.needs_device" if lvl == APPROVED else "access.needs_pin"), None


def connect_target(path):
    """The station a connect calls ("/api/connect?url=ax25:///N0CALL-10?freq=144920"), and its frequency."""
    query = urllib.parse.urlparse(path).query
    url = (urllib.parse.parse_qs(query).get("url") or [""])[0]
    to = sessions.target(f"connect {url}") or ("CMS" if url.startswith("telnet") else "?")
    freq = urllib.parse.parse_qs(urllib.parse.urlparse(url).query).get("freq") or [""]
    return to, int(freq[0]) * 1000 if freq[0].isdigit() else None


def refusal(code):
    status = ("403 Forbidden" if code == "access.needs_device" else "401 Unauthorized" if code == "access.needs_pin"
              else "409 Conflict")
    body = json.dumps({"ok": False, "code": code, "error": texts.render(f"error.{code}")}).encode()
    return (f"HTTP/1.1 {status}\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n"
            "Connection: close\r\n\r\n").encode() + body


def parse(head):
    """(request line, [(name, value)]) from a request head without its blank line, or None."""
    lines = head.decode("latin-1").split("\r\n")
    parts = lines[0].split(" ")
    if len(parts) != 3 or not parts[2].startswith("HTTP/1."):
        return None
    headers = []
    for line in lines[1:]:
        name, sep, value = line.partition(":")
        if not sep or not name.strip():
            return None
        headers.append((name.strip(), value.strip()))
    return lines[0], headers


def websocket(headers):
    return any(n.lower() == "upgrade" and v.lower() == "websocket" for n, v in headers)


def passed(line, headers):
    """The head sent on to Pat: a websocket's as it came, any other with Connection: close."""
    if not websocket(headers):
        headers = [(n, v) for n, v in headers if n.lower() not in HOP] + [("Connection", "close")]
    return (line + "\r\n" + "".join(f"{n}: {v}\r\n" for n, v in headers) + "\r\n").encode("latin-1")


async def _pipe(reader, writer):
    try:
        while data := await reader.read(CHUNK):
            writer.write(data)
            await writer.drain()
        if writer.can_write_eof():
            writer.write_eof()
    except (ConnectionError, OSError):
        pass


def _close(*writers):
    for w in writers:
        try:
            w.close()
        except (ConnectionError, OSError, RuntimeError):
            pass


async def handle(reader, writer, upstream, check=allowed):
    try:
        raw = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), HEAD_TIMEOUT_S)
    except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, asyncio.TimeoutError, ConnectionError, OSError):
        return _close(writer)
    head = parse(raw[:-4])
    if head is None:
        writer.write(BAD)
        return _close(writer)
    line, headers = head
    method, path = line.split(" ")[:2]
    peer = (writer.get_extra_info("peername") or ("",))[0]
    lvl = level(method, path)
    why, by = await asyncio.to_thread(check, lvl, peer, cookies(headers))
    if why:
        writer.write(refusal(why.removeprefix("error.")))
        await writer.drain()
        return _close(writer)
    on = await asyncio.to_thread(shared.where) if path.startswith(("/api/qsy", "/api/connect")) else None
    if path.startswith("/api/qsy") and method == "POST" and on:
        # Pat's dialog tunes as the frequency is typed: here the radio moves at the CONNECT, not before;
        # in KISS mode never, and 503 is what Pat says of a radio with no CAT.
        writer.write(NOT_YET if on == "hybrid" else NO_RIG)
        await writer.drain()
        return _close(writer)
    if path.startswith("/api/connect"):
        if on == "kiss":
            path = shared.untuned(path)
            line = " ".join([method, path, *line.split(" ")[2:]])
        to, hz = connect_target(path)
        why = await asyncio.to_thread(shared.ready, path, hz)
        if why:
            writer.write(refusal(why.removeprefix("error.")))
            await writer.drain()
            return _close(writer)
        await asyncio.to_thread(connects.record, "pat-gate", to, hz, by)
    try:
        up_reader, up_writer = await asyncio.open_connection(*upstream)
    except OSError:
        writer.write(DOWN)
        return _close(writer)
    up_writer.write(passed(line, headers))
    back = asyncio.ensure_future(_pipe(up_reader, writer))      # Pat's answer: when it ends, all ends
    ahead = asyncio.ensure_future(_pipe(reader, up_writer))
    try:
        await back
    finally:
        ahead.cancel()
        _close(writer, up_writer)


async def serve(pat, port=config.PORT, upstream=("127.0.0.1", config.PAT_PORT)):
    """Until Pat ends or the unit is stopped: Pat's exit code."""
    try:
        server = await asyncio.start_server(lambda r, w: handle(r, w, upstream), None, port, limit=HEAD_MAX)
    except OSError as exc:
        print(f"pat gate: port {port}: {exc}", file=sys.stderr, flush=True)
        pat.terminate()
        return 1
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, pat.terminate)
    print(f"pat gate: :{port} -> Pat on 127.0.0.1:{upstream[1]}", flush=True)
    async with server:
        code = await asyncio.to_thread(pat.wait)
    return 0 if code in (0, -signal.SIGTERM) else code or 1


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    pat = subprocess.Popen(argv or ["/usr/bin/pat", "http"])
    return asyncio.run(serve(pat))


if __name__ == "__main__":
    sys.exit(main())
