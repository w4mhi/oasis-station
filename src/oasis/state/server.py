"""oasis-state's doors around the core: the local socket for oasis processes,
and Server-Sent Events over HTTP for browsers.

Local socket (/run/oasis/state.sock), one JSON object per line, both ways:

    {"hello": "oasis-detect"}                       names a client that stays connected
                                                    (its connect and disconnect are logged)
    {"publish": "hardware.detect", "data": {...}}   a detector event
    {"call": "assign", "id": 7, "args": {...}, "source": "oasis-web"}
                                                    -> {"reply": 7, "ok": true, "result": ...}
                                                    -> {"reply": 7, "ok": false, "code": ..., "values": ..., "error": ...}
    {"subscribe": ["hardware.*"]}                   -> retained values, then {"event": envelope} as they happen

A named client may also PROVIDE calls (decision: the process that owns the
thing does the thing; oasis-detect owns Bluetooth, so it pairs):

    {"provide": ["bluetooth.scan", ...]}            calls this client answers
    -> {"request": "bluetooth.scan", "id": 3, "args": {...}, "source": "oasis-web"}
    <- {"answer": 3, "ok": true, "result": ...}     or ok false with code and values
    {"publish": "bluetooth.pairing", "data": {...}, "level": "info"}
                                                    what it does, as events (core.PROVIDED_TOPICS)

A provided topic may also come one-off, from a client that never said hello, when
it names its source (client.publish: oasis-web's routes):

    {"publish": "satellites.settings", "data": {...}, "source": "oasis-web"}

A call to a provided name is forwarded, and its answer goes back to the caller.
With no provider connected it is refused (state.no_provider), never left
waiting; a provider must answer within FORWARD_S.

A line that is not JSON, or not one of these, is answered with {"error": ...}
and the connection stays open: one bad client line is not a reason to drop it.
"""
import asyncio
import fnmatch
import json
import os
import sqlite3

from oasis.common import db, devices, diag
from oasis.state import core

PUBLISHABLE = {"hardware.detect"}
FORWARD_S = 10.0        # a provider answers at once; the work itself reports by events
QUEUE_MAX = 1000        # a browser further behind than this is dropped, never waited for


def _line(obj):
    return (json.dumps(obj) + "\n").encode()


def _matches(topic, patterns):
    return any(fnmatch.fnmatchcase(topic, p) for p in patterns)


class Browser:
    """One SSE stream: its queue, the topic families it asked for, and whether it
    fell so far behind that it was dropped (its stream then closes, and the
    browser's EventSource reconnects to a fresh retained picture)."""

    def __init__(self, families):
        self.queue = asyncio.Queue(QUEUE_MAX)
        self.families = set(families)
        self.overflowed = False

    def wants(self, topic):
        return not self.families or topic.split(".", 1)[0] in self.families


# What the reconciler compares: a change to any of these makes it look again.
POKES = {"hardware.devices", "hardware.services", "hardware.intent", "state.plugins", "safety.status"}


class Server:
    def __init__(self, state, socket_path, http_host="0.0.0.0", http_port=None, sampler=None, sample_s=5,
                 reconciler=None, tasks=()):
        self.state = state
        # The reconciler (state/reconciler.py), poked by whatever it compares.
        self.reconciler = reconciler(state, self.broadcast) if reconciler else None
        # Other work that lives as long as the service: (state, broadcast) -> coroutine.
        self.extra = list(tasks)
        # The masthead's picture (common/status.snapshot), built here once for
        # every page instead of by each page polling: only while a browser is
        # connected, and at once when the first one arrives.
        self.sampler, self.sample_s = sampler, sample_s
        self.sample_wake = None
        self.socket_path = socket_path
        self.http_host, self.http_port = http_host, http_port
        self.local = []                 # [(writer, patterns)]
        self.browsers = []              # [Browser]
        self.servers = []
        self.tasks = set()              # one per local connection, cancelled on close
        self.providers = {}             # call name -> (writer, client name)
        self.pending = {}               # forwarded id -> (future, writer)
        self.forwarded = 0
        self.followers = 0              # DIAG's FOLLOW streams open now (state/sse.py)

    # -- fan-out ------------------------------------------------------------------

    def broadcast(self, events):
        if self.reconciler and any(env["topic"] in POKES for env in events):
            self.reconciler.poke()
        for env in events:
            for writer, patterns in list(self.local):
                if not _matches(env["topic"], patterns):
                    continue
                if writer.is_closing():
                    self.local.remove((writer, patterns))
                    continue
                try:
                    writer.write(_line({"event": env}))
                except (ConnectionError, RuntimeError):
                    self.local.remove((writer, patterns))   # gone mid-write: its reader ends the task
            for browser in list(self.browsers):
                if not browser.wants(env["topic"]):
                    continue
                try:
                    browser.queue.put_nowait(env)
                except asyncio.QueueFull:
                    browser.overflowed = True
                    self.browsers.remove(browser)

    # -- the local socket ---------------------------------------------------------

    async def _local(self, reader, writer):
        name = None
        task = asyncio.current_task()
        self.tasks.add(task)
        try:
            while True:
                raw = await reader.readline()
                if not raw:
                    break
                try:
                    msg = json.loads(raw)
                    if not isinstance(msg, dict):
                        raise ValueError("not an object")
                except ValueError as exc:
                    writer.write(_line({"error": f"bad line: {exc}"}))
                    continue
                try:
                    if "hello" in msg:
                        if name is None:
                            name = str(msg["hello"])[:64]
                            self.broadcast(self.state.client(name, True))
                    elif "publish" in msg:
                        topic = msg["publish"]
                        data = msg.get("data")
                        if topic in PUBLISHABLE and isinstance(data, dict):
                            self.broadcast(self.state.detect(data, source=name or "unnamed"))
                        elif self.state.accepts(topic) and (name or msg.get("source")) and isinstance(data, (dict, list)):
                            # A one-off publish names its source as a one-off call does: no hello, so
                            # no connect and disconnect logged for a route that says one thing.
                            self.broadcast(self.state.relay(topic, data, name or str(msg["source"])[:64], msg.get("level")))
                        else:
                            writer.write(_line({"error": f"cannot publish {topic!r}"}))
                            continue
                    elif "provide" in msg:
                        if name is None or not isinstance(msg["provide"], list):
                            writer.write(_line({"error": "provide needs a hello first, and a list"}))
                            continue
                        for call in msg["provide"]:
                            self.providers[str(call)] = (writer, name)
                    elif "answer" in msg:
                        pending = self.pending.pop(msg["answer"], None)
                        if pending is not None and not pending[0].done():
                            pending[0].set_result(msg)
                    elif "call" in msg:
                        source = str(msg.get("source") or name or "unnamed")[:64]
                        if msg["call"] in self.providers:
                            self._spawn(self._forward(msg, source, writer))
                        else:
                            writer.write(_line(self._call(msg, source)))
                    elif "subscribe" in msg:
                        patterns = [str(p) for p in msg["subscribe"]] or ["*"]
                        for topic, env in self.state.retained.items():
                            if _matches(topic, patterns):
                                writer.write(_line({"event": env}))
                        self.local.append((writer, patterns))
                    else:
                        writer.write(_line({"error": "unknown message"}))
                except sqlite3.Error as exc:        # this line fails; the connection and its next lines go on
                    print(f"oasis-state: a line from {name or 'unnamed'}: {exc!r}", flush=True)
                    writer.write(_line({"error": f"database: {exc}"}))
                await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            self.tasks.discard(task)
            self.local = [(w, p) for w, p in self.local if w is not writer]
            self._drop_provider(writer)
            try:
                if name is not None:
                    self.broadcast(self.state.client(name, False))
            except sqlite3.Error as exc:
                print(f"oasis-state: {name} leaving: {exc!r}", flush=True)
            finally:
                writer.close()

    # -- forwarded calls -----------------------------------------------------------

    def _spawn(self, coro):
        task = asyncio.ensure_future(coro)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def _forward(self, msg, source, caller):
        """Ask the provider, then answer the caller with what it said."""
        rid, name = msg.get("id"), msg["call"]
        provider, _ = self.providers[name]
        self.forwarded += 1
        fid = self.forwarded
        future = asyncio.get_running_loop().create_future()
        self.pending[fid] = (future, provider)
        try:
            provider.write(_line({"request": name, "id": fid, "args": msg.get("args") or {}, "source": source}))
            answer = await asyncio.wait_for(future, FORWARD_S)
        except (ConnectionError, RuntimeError, asyncio.TimeoutError):
            self.pending.pop(fid, None)
            answer = {"ok": False, "code": "state.no_answer", "values": {"name": name}}
        reply = {"reply": rid, "ok": bool(answer.get("ok"))}
        if reply["ok"]:
            reply["result"] = answer.get("result")
        else:
            reply.update(code=answer.get("code", "state.refused"), values=answer.get("values") or {},
                         error=answer.get("error", answer.get("code", "")))
        try:
            caller.write(_line(reply))
            await caller.drain()
        except (ConnectionError, RuntimeError):
            pass

    def _drop_provider(self, writer):
        gone = [call for call, (w, _) in self.providers.items() if w is writer]
        if not gone:
            return
        for call in gone:
            del self.providers[call]
        for fid, (future, w) in list(self.pending.items()):
            if w is writer:
                del self.pending[fid]
                if not future.done():
                    future.set_exception(ConnectionError("provider gone"))

    def _call(self, msg, source):
        rid = msg.get("id")
        if msg["call"] in core.PROVIDED_CALLS:
            return {"reply": rid, "ok": False, "code": "state.no_provider", "values": {"name": msg["call"]},
                    "error": f"no provider for {msg['call']}"}
        if msg["call"] == "diag":
            # Read-only, and the reconciler's to answer: what it decides on (DIAG).
            return {"reply": rid, "ok": True, "result": self.reconciler.facts() if self.reconciler else []}
        try:
            result, events = self.state.call(msg["call"], msg.get("args") or {}, source)
        except (devices.DeviceError, core.CallError) as exc:
            values = {k: str(v) for k, v in exc.values.items()}
            return {"reply": rid, "ok": False, "code": exc.code, "values": values, "error": str(exc)}
        except sqlite3.Error as exc:
            print(f"oasis-state: {msg['call']}: {exc!r}", flush=True)
            return {"reply": rid, "ok": False, "code": "state.database", "values": {}, "error": str(exc)}
        self.broadcast(events)
        return {"reply": rid, "ok": True, "result": result}

    def followed(self, key, unit=None):
        """The units DIAG may follow for a row; None on a bus with no services (oasis-traffic)."""
        if self.reconciler is None:
            return None
        return diag.followed(self.reconciler.facts() + diag.core_rows(), key, unit)

    # -- the masthead sampler ------------------------------------------------------

    def sample_now(self):
        if self.sample_wake is not None:
            self.sample_wake.set()

    async def _sample(self):
        loop = asyncio.get_running_loop()
        while True:
            if not self.browsers:
                await self.sample_wake.wait()        # nobody is looking: no work
            self.sample_wake.clear()
            # The whole ledger, base components too (webssh is not a plugin:
            # plugins-only made Web SSH read NOT INSTALLED). sqlite: this thread.
            installed = set(db.installed_components(self.state.conn))
            try:
                data = await loop.run_in_executor(None, self.sampler, installed)
            except Exception as exc:                 # a failed sample is skipped, never fatal
                print(f"oasis-state: status sample failed: {exc!r}", flush=True)
            else:
                self.broadcast(self.state.system_status(data))
            try:
                await asyncio.wait_for(self.sample_wake.wait(), self.sample_s)
            except asyncio.TimeoutError:
                pass

    # -- start -------------------------------------------------------------------

    async def start(self):
        self.broadcast(self.state.start())
        if self.sampler is not None:
            self.sample_wake = asyncio.Event()
            self._spawn(self._sample())
        if self.reconciler is not None:
            self._spawn(self.reconciler.run())
        for task in self.extra:
            self._spawn(task(self.state, self.broadcast))
        if os.path.exists(self.socket_path):
            os.unlink(self.socket_path)         # a stale socket from a previous run
        unix = await asyncio.start_unix_server(self._local, path=self.socket_path)
        os.chmod(self.socket_path, 0o660)
        self.servers.append(unix)
        if self.http_port is not None:
            from oasis.state import sse
            http = await asyncio.start_server(
                lambda r, w: sse.handle(self, r, w), host=self.http_host, port=self.http_port)
            self.servers.append(http)
            self.http_bound = http.sockets[0].getsockname()[1]
        return self

    async def close(self):
        for s in self.servers:
            s.close()
        for task in list(self.tasks):
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)
        for s in self.servers:
            await s.wait_closed()
