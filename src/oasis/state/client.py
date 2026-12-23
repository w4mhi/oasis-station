"""Talking to oasis-state over its local socket, for other oasis processes.

call() is for oasis-web: one request, one reply, then close. Publisher is for
producers that stay connected (oasis-detect): it reconnects with a backoff and
tells its owner when it has (re)connected, so the owner can send a fresh
snapshot. A Publisher may also provide calls: oasis-state forwards them to it
as requests, and on_request answers each one (server.py).
"""
import json
import os
import socket
import threading
import time

from oasis.common import texts

SOCKET_ENV = "OASIS_STATE_SOCKET"
DEFAULT_SOCKET = "/run/oasis/state.sock"


def socket_path():
    return os.environ.get(SOCKET_ENV) or DEFAULT_SOCKET


class StateUnavailable(OSError):
    """oasis-state is not running, or did not answer in time."""


class StateRefused(texts.CodedError):
    """oasis-state refused the call: code and values as it sent them."""


def publish(topic, data, source="oasis-web", level=None, timeout=2.0, path=None):
    """Publish one provided topic, one-off (no hello: nothing logged about a connection).
    True when it was written; best effort, never raises: oasis-state may be down."""
    msg = {"publish": topic, "data": data, "source": source}
    if level:
        msg["level"] = level
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            sock.connect(path or socket_path())
            sock.sendall((json.dumps(msg) + "\n").encode())
        return True
    except OSError:
        return False


def call(name, args=None, source="oasis-web", timeout=5.0, path=None):
    """Make one call and return its result, or raise StateRefused / StateUnavailable."""
    try:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        sock.connect(path or socket_path())
    except OSError as exc:
        raise StateUnavailable(f"oasis-state is not reachable: {exc}") from exc
    try:
        with sock, sock.makefile("rwb") as f:
            # No hello: hello marks a client that stays connected, and a
            # one-off call would otherwise log a connect and a disconnect.
            msg = {"call": name, "id": 1, "args": args or {}, "source": source}
            f.write((json.dumps(msg) + "\n").encode())
            f.flush()
            while True:
                raw = f.readline()
                if not raw:
                    raise StateUnavailable("oasis-state closed the connection without replying")
                msg = json.loads(raw)
                if msg.get("reply") == 1:
                    break
    except (OSError, ValueError) as exc:
        if isinstance(exc, StateUnavailable):
            raise
        raise StateUnavailable(f"oasis-state did not answer: {exc}") from exc
    if not msg.get("ok"):
        raise StateRefused(msg.get("code", "state.refused"), **msg.get("values", {}))
    return msg.get("result")


class Refused(texts.CodedError):
    """What a provider's on_request raises to refuse a call: the caller gets
    the code and values, in the station's language."""


class Publisher:
    """A producer's connection: send() returns False when it is down, and
    connect() is tried again no sooner than the backoff allows.

    send() may be called from any thread (a pairing runs on its own); the
    socket is read only by the owner's loop, through read()."""

    BACKOFF = (1, 2, 5, 10, 30)

    def __init__(self, name, path=None, provides=(), on_request=None, subscribe=(), on_event=None):
        self.name = name
        self.path = path or socket_path()
        self.provides = list(provides)
        self.on_request = on_request        # (call, args, source) -> result, or raises Refused
        self.subscribe = list(subscribe)    # topic patterns; their events go to on_event
        self.on_event = on_event
        self.sock = None
        self.failures = 0
        self.next_try = 0.0
        self.lock = threading.Lock()
        self.buffer = b""

    @property
    def connected(self):
        return self.sock is not None

    def due(self):
        return not self.connected and time.monotonic() >= self.next_try

    def wait(self):
        """Seconds until the next connect attempt is due (for a select timeout)."""
        return max(0.0, self.next_try - time.monotonic())

    def connect(self):
        try:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.connect(self.path)
            s.sendall((json.dumps({"hello": self.name}) + "\n").encode())
            if self.provides:
                s.sendall((json.dumps({"provide": self.provides}) + "\n").encode())
            if self.subscribe:
                s.sendall((json.dumps({"subscribe": self.subscribe}) + "\n").encode())
        except OSError:
            self.failures += 1
            self.next_try = time.monotonic() + self.BACKOFF[min(self.failures, len(self.BACKOFF)) - 1]
            return False
        self.sock, self.failures, self.buffer = s, 0, b""
        return True

    def _write(self, obj):
        with self.lock:
            sock = self.sock
            if sock is None:
                return False
            try:
                sock.sendall((json.dumps(obj) + "\n").encode())
                return True
            except OSError:
                pass
        self._lost()
        return False

    def provide(self, calls):
        """Provide more calls, now and after every reconnect."""
        self.provides += [c for c in calls if c not in self.provides]
        return self._write({"provide": self.provides})

    def send(self, topic, data, level=None):
        msg = {"publish": topic, "data": data}
        if level:
            msg["level"] = level
        return self._write(msg)

    def read(self):
        """The socket is readable: answer the requests that came, hand events
        to on_event, ignore anything else (an error line). Returns True when
        oasis-state went away; the owner then tries again after the first
        backoff step."""
        try:
            data = self.sock.recv(65536)
        except OSError:
            data = b""
        if not data:
            self._lost()
            return True
        self.buffer += data
        while b"\n" in self.buffer:
            raw, self.buffer = self.buffer.split(b"\n", 1)
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            if isinstance(msg, dict) and "request" in msg:
                self._write(self._answer(msg))
            elif isinstance(msg, dict) and "event" in msg and self.on_event is not None:
                self.on_event(msg["event"])
        return False

    def _answer(self, msg):
        out = {"answer": msg.get("id")}
        if self.on_request is None:
            return dict(out, ok=False, code="state.unknown_call", values={"name": str(msg["request"])})
        try:
            result = self.on_request(msg["request"], msg.get("args") or {}, msg.get("source") or "")
        except Refused as exc:
            return dict(out, ok=False, code=exc.code, values={k: str(v) for k, v in exc.values.items()},
                        error=str(exc))
        return dict(out, ok=True, result=result)


    def _lost(self):
        self.close()
        self.failures = 1
        self.next_try = time.monotonic() + self.BACKOFF[0]

    def close(self):
        with self.lock:
            if self.sock is not None:
                try:
                    self.sock.close()
                finally:
                    self.sock = None


def publish_once(source, topic, data, level="info", path=None):
    """One logged event from a process that is not a provider (oasis-web, Pat's
    gate): connect, publish, close. False when oasis-state is down; the event
    is then lost, never the action that made it."""
    pub = Publisher(source, path=path)
    if not pub.connect():
        return False
    try:
        return pub.send(topic, data, level)
    finally:
        pub.close()
