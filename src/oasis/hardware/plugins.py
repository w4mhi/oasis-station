"""The plugins oasis-detect runs: each installed plugin's detection methods
(manifest "detect") and calls (manifest "provides").

Which plugins are installed comes from oasis-state's retained state.plugins:
the first one loads them, and a later one that names a different set of
detection plugins ends oasis-detect, which systemd starts again (Restart=always)
with the new set. That is how an install or a removal reaches the detector: once
oasis-web has recorded it, never before (the root worker only writes a result).
Without oasis-state (no --publish) the ledger in state.db is read once instead.

A plugin that fails to load is reported and skipped: USB detection, and every
other plugin, must not stop because one plugin is broken.
"""
import sys

from oasis.common import features
from oasis.state.client import Refused


class Plugins:
    def __init__(self, kinds, sources, publisher=None, entry=features.entry, manifests=features.detection_plugins):
        self.kinds = kinds
        self.sources = sources          # the detector's list: a watcher added here is watched
        self.publisher = publisher
        self.entry, self.manifests = entry, manifests
        self.loaded = None              # plugin ids, or None before the first load
        self.handlers = []
        self.calls = {}                 # call -> handler

    def load(self, installed):
        wanted = set(installed) & set(self.manifests())
        self.loaded = wanted
        for pid in sorted(wanted):
            try:
                self._load(pid, self.manifests()[pid])
            except Exception as exc:    # a broken plugin is skipped, never fatal
                print(f"oasis-detect: plugin {pid} not loaded: {exc!r}", file=sys.stderr, flush=True)

    def _load(self, pid, m):
        watcher = None
        for _method, ref in m.get("detect", {}).items():
            w = self.entry(ref)(self.kinds)
            if w.wanted():
                self.sources.append(w.start())
                watcher = w
        provides = m.get("provides")
        if provides and self.publisher is not None:
            handler = self.entry(provides["handler"])(self.kinds, self.publisher.send, watcher)
            self.handlers.append(handler)
            for call in provides.get("calls", []):
                self.calls[call] = handler
            self.publisher.provide(provides.get("calls", []))
            handler.republish()
        print(f"oasis-detect: plugin {pid} loaded", file=sys.stderr, flush=True)

    def handle(self, call, args, source):
        handler = self.calls.get(call)
        if handler is None:
            raise Refused("state.unknown_call", name=call)
        return handler.handle(call, args, source)

    def republish(self):
        """After a reconnect: each provider's retained state again."""
        for handler in self.handlers:
            handler.republish()

    def on_event(self, env):
        if env.get("topic") != "state.plugins":
            return
        installed = set((env.get("data") or {}).get("installed", []))
        if self.loaded is None:
            self.load(installed)
            return
        now = installed & set(self.manifests())
        if now != self.loaded:
            raise SystemExit(f"oasis-detect: detection plugins changed from {sorted(self.loaded)} "
                             f"to {sorted(now)}; exiting so systemd starts it with them")
