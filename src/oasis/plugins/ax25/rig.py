"""The RT-950's frequency as a rigctld, for Pat: loopback only, no PTT. Pat sets
it before a connect and puts the old one back after the session, failed or not:
that is how Winlink borrows the radio from APRS (radio.py).

Pat takes one line a command within a second, and loads its rigs only at its
start: so this answers whether the cable is there or not. Besides rigctld's:

  \\oasis_hold     a CONNECT is coming: RPRT 0 once the radio is not transmitting
  \\oasis_retune   the operator's RETUNE
  \\oasis_state    the radio's state, one line of JSON
"""
import json
import socket

PORT = 4540
ANSWER_S = 0.9
HOLD_WAIT_S = 5
LINE_MAX = 200
OK, REFUSED, BUSY = b"RPRT 0\n", b"RPRT -9\n", b"RPRT -6\n"


def ask(command, timeout=1.0, port=PORT):
    """One command's line, or None when the link does not run."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout) as s:
            s.sendall(command.encode() + b"\n")
            with s.makefile("rb") as f:
                return f.readline().decode("utf-8", "replace").strip() or None
    except OSError:
        return None


def state(ask=ask):
    """The radio's state as the link has it, or None."""
    try:
        doc = json.loads(ask("\\oasis_state") or "")
    except ValueError:
        return None
    return doc if isinstance(doc, dict) else None


class Client:
    def __init__(self, sock):
        self.sock, self.buf = sock, b""
        self.pending = None                             # (command's word, until, ask token)


class Server:
    def __init__(self, radio, port=PORT):
        self.radio, self.clients = radio, []
        self.srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.srv.bind(("127.0.0.1", port))              # never 0.0.0.0: it moves a transmitter
        self.srv.listen(4)

    def fds(self):
        return [self.srv, *(c.sock for c in self.clients)]

    def _drop(self, c):
        c.sock.close()
        c.sock = None
        if c in self.clients:
            self.clients.remove(c)

    def _reply(self, c, line):
        c.pending = None
        if c.sock is None:
            return
        try:
            c.sock.sendall(line)
        except OSError:
            self._drop(c)

    def step(self, ready, now, cable):
        if self.srv in ready:
            sock, _ = self.srv.accept()
            sock.setblocking(False)
            self.clients.append(Client(sock))
        for c in list(self.clients):
            if c.sock in ready:
                try:
                    data = c.sock.recv(4096)
                except BlockingIOError:
                    data = None
                except OSError:
                    data = b""
                if data == b"" or len(c.buf) > LINE_MAX:
                    self._drop(c)
                    continue
                c.buf += data or b""
            if c.pending:
                self._wait(c, now)
            while c.sock is not None and not c.pending and b"\n" in c.buf:
                line, c.buf = c.buf.split(b"\n", 1)
                self._command(c, line.decode("ascii", "replace").split(), now, cable)

    def _wait(self, c, now):
        word, until, token = c.pending
        if word == "hold":
            if self.radio.hold(now):
                self._reply(c, OK)
            elif now > until:
                self._reply(c, BUSY)
        elif now > until:                               # Pat is told no, so Winlink does not have it
            token["late"] = True
            self._reply(c, REFUSED)
            if token["hz"] != self.radio.aprs_hz():
                self.radio.borrow(self.radio.aprs_hz(), lambda ok: None)

    def _command(self, c, words, now, cable):
        word, args = (words[0].lstrip("\\") if words else ""), words[1:]
        r = self.radio
        hybrid = cable and r.mode == "hybrid"
        if word in ("dump_caps", "1"):
            self._reply(c, b"Caps dump for model: OASIS RT-950\n")
        elif word == "chk_vfo":
            self._reply(c, b"CHKVFO 0\n")
        elif word in ("get_freq", "f"):
            self._reply(c, f"{r.dial()}\n".encode() if hybrid and r.hz else REFUSED)
        elif word in ("set_freq", "F"):
            try:
                hz = round(float(args[0]))
            except (IndexError, ValueError):
                return self._reply(c, REFUSED)
            if not hybrid:
                return self._reply(c, REFUSED)
            token = {"hz": hz, "late": False}
            c.pending = ("set", now + ANSWER_S, token)
            r.borrow(hz, lambda ok: None if token["late"] else self._reply(c, OK if ok else REFUSED))
        elif word == "oasis_hold":
            if not hybrid:
                return self._reply(c, OK)               # nothing to wait for: APRS does not have it
            c.pending = ("hold", now + HOLD_WAIT_S, None)
            self._wait(c, now)
        elif word == "oasis_retune":
            r.retune()
            self._reply(c, OK if hybrid else REFUSED)
        elif word == "oasis_state":
            doc = dict(r.state(), cable=cable, mode=r.mode if cable else None, heard=None)
            self._reply(c, json.dumps(doc).encode() + b"\n")
        else:
            self._reply(c, b"RPRT -11\n")               # not available: the PTT among them
