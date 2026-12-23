"""What install shows while it works, so a slow step never looks stuck (the
maintainer, 2026-10-09): a counted step redraws one line in place on a
terminal (at most twice a second), else writes a line every 10 %; a step that
only waits (pip, apt, a feature's installer) says how long it has been
running, every 10 s, once it has taken 5. Standard library only: install runs
before the venv exists."""
import sys
import threading
import time


def _tty(out):
    try:
        return out.isatty()
    except (AttributeError, ValueError):
        return False


class Count:
    """label: n of total (and MB of MB when sizes are given), as the stick builder's."""

    def __init__(self, label, total, size=0, out=None, tty=None, clock=time.monotonic):
        self.label, self.total, self.size = label, max(total, 0), size
        self.out = out or sys.stdout
        self.tty = _tty(self.out) if tty is None else tty
        self.clock = clock
        self.n = self.done = 0
        self.shown, self.tenth = -1.0, -1

    def text(self):
        pct = 100 * (self.done if self.size else self.n) // max(self.size or self.total, 1)
        mb = f"{self.done >> 20} of {self.size >> 20} MB, " if self.size else ""
        return f"  {self.label}: {pct}% ({mb}{self.n} of {self.total})"

    def add(self, nbytes=0):
        self.n += 1
        self.done += nbytes
        if self.tty:
            now = self.clock()
            if now - self.shown >= 0.5 or self.n == self.total:
                self.shown = now
                self.out.write("\r" + self.text() + "\033[K")
                self.out.flush()
        else:
            tenth = 10 * (self.done if self.size else self.n) // max(self.size or self.total, 1)
            if tenth > self.tenth:
                self.tenth = tenth
                self.out.write(self.text() + "\n")
                self.out.flush()

    def finish(self):
        if self.tty and self.n:
            self.out.write("\n")
            self.out.flush()


class Waiting:
    """A context: while the block runs, 'label: still running, 25 s' every
    every_s once after_s have passed; nothing for a quick one."""

    def __init__(self, label, out=None, after_s=5.0, every_s=10.0, clock=time.monotonic):
        self.label, self.after_s, self.every_s, self.clock = label, after_s, every_s, clock
        self.out = out or sys.stdout
        self.stop = threading.Event()
        self.thread = None
        self.start = None

    def _beat(self):
        if self.stop.wait(self.after_s):
            return
        while True:
            self.out.write(f"  {self.label}: still running, {int(self.clock() - self.start)} s\n")
            self.out.flush()
            if self.stop.wait(self.every_s):
                return

    def __enter__(self):
        self.start = self.clock()
        self.thread = threading.Thread(target=self._beat, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.stop.set()
        self.thread.join()
        return False

    def seconds(self):
        return int(self.clock() - self.start)
