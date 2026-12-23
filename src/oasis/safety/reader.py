"""oasis-safety's battery reader: an installed plugin's (manifest "safety":
{"battery": module}) run as oasis-safety's child on the system Python, its
lines read by a thread. oasis-safety owns it: no oasis-state, no reconciler
(decision 8). Started while the plugin is installed, again RETRY_S after it
ends, stopped when the plugin goes."""
import json
import os
import queue
import subprocess
import threading
import time

from oasis.common import paths

SYSTEM_PYTHON = "/usr/bin/python3"
RETRY_S = 30


class Reader:
    def __init__(self, python=SYSTEM_PYTHON, popen=subprocess.Popen, clock=time.monotonic):
        self.python, self.popen, self.clock = python, popen, clock
        self.module = None
        self.proc = None
        self.lines = queue.Queue()
        self.started_at = None
        self.ended_at = None

    def want(self, module):
        """module: the installed plugin's reader, or None. Starts, restarts or stops it."""
        now = self.clock()
        if module != self.module:
            self.stop()
            self.module, self.ended_at = module, None
        if module is None:
            return
        if self.proc is not None and self.proc.poll() is not None:
            self.proc, self.ended_at = None, now
            print(f"oasis-safety: the battery reader ended; again in {RETRY_S} s", flush=True)
        if self.proc is None and (self.ended_at is None or now - self.ended_at >= RETRY_S):
            self.start(now)

    def start(self, now):
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        env = {**os.environ, "PYTHONPATH": root, "OASIS_DATA_DIR": os.fspath(paths.data_dir())}
        try:
            self.proc = self.popen([self.python, "-m", self.module], env=env, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=None, text=True, bufsize=1)
        except OSError as exc:
            print(f"oasis-safety: the battery reader did not start: {exc}", flush=True)
            self.proc, self.ended_at = None, now
            return
        self.started_at = now
        threading.Thread(target=self._read, args=(self.proc,), daemon=True, name="battery-reader").start()

    def _read(self, proc):
        for line in proc.stdout:
            try:
                doc = json.loads(line)
            except ValueError:
                continue
            if isinstance(doc, dict):
                self.lines.put(doc)

    def drain(self):
        out = []
        while True:
            try:
                out.append(self.lines.get_nowait())
            except queue.Empty:
                return out

    def stop(self):
        if self.proc is None:
            return
        self.proc.terminate()
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        self.proc = None
