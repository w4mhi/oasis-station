"""The browser door: Server-Sent Events over a minimal HTTP/1.1 server.

    GET /events?topics=hardware,state     the stream: retained values first, then events
    GET /health                           {"ok": true, "browsers": n}
    GET /journal?key=<row>[&unit=]        DIAG's FOLLOW: a service's journal as it is
                                          written (state/journal.py), one line a message

Each message is one envelope: "id: <seq>" and "data: <json>". A comment line
every 15 s keeps the connection open through the Wi-Fi and any proxy. A
browser that falls 1000 events behind is dropped; its EventSource reconnects
and gets a fresh retained picture, which is all it needs.

CORS is open (*): the stream is read-only and a station is reached by IP,
hostname and AP address alike, so any fixed origin would break two of three.
"""
import asyncio
import json
from urllib.parse import parse_qs, urlsplit

KEEPALIVE_S = 15
HEADER_LIMIT = 8192

CORS = "Access-Control-Allow-Origin: *\r\n"


def _head(status, content_type, extra=""):
    return (f"HTTP/1.1 {status}\r\nContent-Type: {content_type}\r\nCache-Control: no-store\r\n"
            f"{CORS}{extra}\r\n").encode()


async def _request(reader):
    raw = await reader.readuntil(b"\r\n\r\n")
    if len(raw) > HEADER_LIMIT:
        raise ValueError("headers too large")
    line = raw.split(b"\r\n", 1)[0].decode("latin-1")
    method, target, _ = line.split(" ", 2)
    return method, urlsplit(target)


async def handle(server, reader, writer):
    task = asyncio.current_task()
    server.tasks.add(task)
    try:
        await _handle(server, reader, writer)
    finally:
        server.tasks.discard(task)


async def _handle(server, reader, writer):
    try:
        method, url = await asyncio.wait_for(_request(reader), 10)
    except (ValueError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, asyncio.TimeoutError,
            ConnectionError):
        writer.close()
        return
    try:
        if method == "OPTIONS":
            writer.write(f"HTTP/1.1 204 No Content\r\n{CORS}Access-Control-Allow-Methods: GET\r\n\r\n".encode())
        elif method == "GET" and url.path == "/events":
            await _stream(server, reader, writer, url)
            return
        elif method == "GET" and url.path == "/journal":
            await _journal(server, reader, writer, url)
            return
        elif method == "GET" and url.path == "/health":
            body = json.dumps({"ok": True, "browsers": len(server.browsers)}).encode()
            writer.write(_head("200 OK", "application/json", f"Content-Length: {len(body)}\r\n") + body)
        else:
            writer.write(_head("404 Not Found", "text/plain", "Content-Length: 9\r\n") + b"not found")
        await writer.drain()
    except ConnectionError:
        pass
    finally:
        writer.close()


def _plain(status, text):
    body = text.encode()
    return _head(status, "text/plain", f"Content-Length: {len(body)}\r\n") + body


async def _journal(server, reader, writer, url):
    """One follower: its own journalctl, ended when the browser goes. Anything
    but 200 ends an EventSource for good, so a refusal is never retried."""
    from oasis.state import journal
    query = parse_qs(url.query)
    units = server.followed(query.get("key", [""])[0], query.get("unit", [None])[0])
    proc = None
    try:
        if units is None:
            writer.write(_plain("404 Not Found", "not found"))
        elif server.followers >= journal.MAX_FOLLOWERS:
            writer.write(_plain("503 Service Unavailable", "too many followers"))
        elif (proc := await journal.start(units)) is None:
            writer.write(_plain("404 Not Found", "no journal"))
        if proc is None:
            await writer.drain()
            return
    except ConnectionError:
        return
    finally:
        if proc is None:
            writer.close()
    server.followers += 1
    gone = asyncio.ensure_future(reader.read())
    coming = None
    try:
        writer.write(_head("200 OK", "text/event-stream", "Connection: keep-alive\r\nX-Accel-Buffering: no\r\n"))
        writer.write(b"retry: 2000\n\n")
        await writer.drain()
        while True:
            coming = coming or asyncio.ensure_future(proc.stdout.readline())
            done, _ = await asyncio.wait({coming, gone}, timeout=KEEPALIVE_S, return_when=asyncio.FIRST_COMPLETED)
            if gone in done:
                break
            if coming in done:
                try:
                    raw = coming.result()
                except ValueError:              # an entry over the limit: skipped
                    raw = b"{}\n"
                coming = None
                if not raw:
                    break                       # journalctl ended: the page asks again
                found = journal.line(raw, units)
                if found is None:
                    continue
                writer.write(f"data: {json.dumps(found)}\n\n".encode())
            else:
                writer.write(b": keepalive\n\n")
            await writer.drain()
    except ConnectionError:
        pass
    finally:
        server.followers -= 1
        for pending in (gone, coming):
            if pending is None:
                continue
            if not pending.done():
                pending.cancel()
            elif not pending.cancelled():
                pending.exception()
        await journal.stop(proc)
        writer.close()


def _message(env):
    return f"id: {env['seq']}\ndata: {json.dumps(env)}\n\n".encode()


async def _stream(server, reader, writer, url):
    from oasis.state.server import Browser
    families = [f for f in ",".join(parse_qs(url.query).get("topics", [])).split(",") if f]
    browser = Browser(families)
    writer.write(_head("200 OK", "text/event-stream", "Connection: keep-alive\r\nX-Accel-Buffering: no\r\n"))
    writer.write(b"retry: 2000\n\n")
    # Count it in before it joins: the others hear the new count live, and this
    # browser gets it once, in the retained picture below (joining first sent
    # it twice).
    server.broadcast(server.state.browser(True))
    server.browsers.append(browser)
    server.sample_now()             # the first browser gets the masthead at once
    gone = getter = None
    try:
        for topic, env in server.state.retained.items():
            if browser.wants(topic):
                writer.write(_message(env))
        await writer.drain()
        # A browser sends nothing after its request, so the reader ending is the
        # one prompt sign it has gone: without watching it, a closed tab would be
        # counted until the next write, up to KEEPALIVE_S later.
        gone = asyncio.ensure_future(reader.read())
        getter = None
        while not browser.overflowed:
            getter = getter or asyncio.ensure_future(browser.queue.get())
            done, _ = await asyncio.wait({getter, gone}, timeout=KEEPALIVE_S,
                                         return_when=asyncio.FIRST_COMPLETED)
            if gone in done:
                break
            if getter in done:
                writer.write(_message(getter.result()))
                getter = None
            else:
                writer.write(b": keepalive\n\n")
            await writer.drain()
    except ConnectionError:
        pass
    finally:
        for pending in (gone, getter):
            if pending is None:
                continue
            if not pending.done():
                pending.cancel()
            elif not pending.cancelled():
                pending.exception()     # a reset connection's error, retrieved so it is not reported
        if browser in server.browsers:
            server.browsers.remove(browser)
        server.broadcast(server.state.browser(False))
        writer.close()
