"""The CAT radio's scope for the console: its lines, assembled from the frames
the sharer sets aside (civ.Line), to every watcher. The radio's data output is
on only while someone watches and off IDLE_S after the last goes: at 115200
baud a scope left running would crowd the controls. Its picture on the radio's
own screen is not touched."""
import json
import queue
import threading
import time

from oasis.plugins.cat import civ

IDLE_S = 5
QUEUE = 8                          # two seconds of lines: a watcher further behind is dropped and redials


class Scope:
    def __init__(self, sharer, address=0xA4, clock=time.monotonic, later=threading.Timer):
        self.sharer, self.address, self.clock, self.later = sharer, address, clock, later
        self.line, self.watchers, self.lock = civ.Line(), set(), threading.Lock()
        self.on, self.left_at = False, None

    def feed(self, body):
        """The sharer's: one scope frame from the radio."""
        line = self.line.feed(body)
        if line is None:
            return
        data = (json.dumps(line, separators=(",", ":")) + "\n").encode()
        with self.lock:
            for q in list(self.watchers):
                try:
                    q.put_nowait(data)
                except queue.Full:
                    self.watchers.discard(q)

    def watch(self):
        q = queue.Queue(QUEUE)
        with self.lock:
            self.watchers.add(q)
            start = not self.on
            self.on = True
        if start:
            self.sharer.ask(civ.scope_output(self.address, True))
        return q

    def leave(self, q):
        with self.lock:
            self.watchers.discard(q)
            if self.watchers:
                return
            self.left_at = self.clock()
        self.later(IDLE_S, self._maybe_off).start()

    def _maybe_off(self):
        with self.lock:
            if self.watchers or self.left_at is None or self.clock() - self.left_at < IDLE_S - 0.1:
                return
            self.on = False
        self.sharer.ask(civ.scope_output(self.address, False))
