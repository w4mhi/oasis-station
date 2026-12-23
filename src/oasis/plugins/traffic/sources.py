"""oasis-traffic-sources: every installed plugin's traffic source, publishing
to oasis-traffic (see __init__). The oasis-detect pattern: this process hosts
the plugins' adapters; the bus stays a bus.

A plugin declares its source in its manifest:

    "traffic": {"source": "module:Class"}

Class(publish) is started once; it reads its decoder's own stream (no
polling: ADS-B listens to dump1090-fa's port 30003) and calls
publish(topic, data) for every station heard (topic traffic.<source>.<id>) and
publish(topic, {"gone": true}) for one not heard any more. republish() sends
everything heard now again: oasis-traffic restarted and lost its picture. A
source may answer calls on the traffic bus: its class lists them in `calls`
and handle(call, args, source) answers (NWR's nwr.ack). A topic not under
traffic. goes to oasis-state (a summary for a tab tag, NWR's nwr.alerts),
and restate(), when a source has it, says it again after oasis-state restarts.

It also runs the recorder (traffic/recorder.py): every station a source
publishes goes through it first, into data/traffic.db for TRAFFIC, and out
with its record count. Nothing comes back from the bus to be recorded.

Which plugins are installed is oasis-state's (state.plugins): when that set of
traffic sources changes, this process exits and the reconciler starts it again
with the new set, as oasis-detect does.

    python -m oasis.plugins.traffic.sources [--traffic PATH] [--state PATH]
"""
import argparse
import select
import sys

from oasis.common import db, features
from oasis.state import client
from oasis.plugins.traffic import SOCKET
from oasis.plugins.traffic.recorder import Recorder

NAME = "oasis-traffic-sources"


def declared():
    """{plugin id: "module:Class"} of every shipped plugin with a traffic source."""
    return {pid: m["traffic"]["source"] for pid, m in features.manifests().items()
            if isinstance(m.get("traffic"), dict) and m["traffic"].get("source")}


def installed_sources(installed):
    return {pid: ref for pid, ref in declared().items() if pid in installed}


class Host:
    def __init__(self, traffic_path=SOCKET, state_path=None, entry=features.entry, recorder=None):
        self.recorder = recorder
        self.traffic = client.Publisher(NAME, path=traffic_path, on_request=self._request)
        self.control = client.Publisher(NAME, path=state_path, subscribe=["state.plugins"], on_event=self._plugins)
        self.entry = entry
        self.sources = {}
        self.calls = {}              # call -> the source that answers it
        self.running = None          # the plugin ids whose sources run
        self.stop = False

    def load(self, installed):
        self.running = set(installed_sources(installed))
        for pid, ref in sorted(installed_sources(installed).items()):
            try:
                self.sources[pid] = self.entry(ref)(self.publish)
                self.calls.update({c: self.sources[pid] for c in getattr(self.sources[pid], "calls", ())})
                print(f"{NAME}: {pid} source started", flush=True)
            except Exception as exc:                 # one plugin's fault never stops the others
                print(f"{NAME}: {pid} source failed to start: {exc!r}", flush=True)
        self.traffic.provide(list(self.calls))      # sent again on every reconnect

    def _request(self, call, args, source):
        if call not in self.calls:
            raise client.Refused("state.unknown_call", name=call)
        return self.calls[call].handle(call, args, source)

    def publish(self, topic, data):
        if not topic.startswith("traffic."):
            return self.control.send(topic, data)
        if self.recorder is not None:
            data = self.recorder.record(topic, data)       # recorded even while the bus is down
        return self.traffic.send(topic, data)

    def _plugins(self, env):
        now = set(installed_sources(set((env.get("data") or {}).get("installed", []))))
        if self.running is not None and now != self.running:
            print(f"{NAME}: traffic sources changed ({sorted(self.running)} -> {sorted(now)}): restarting", flush=True)
            self.stop = True

    def run(self):
        while not self.stop:
            for pub in (self.traffic, self.control):
                if pub.due() and pub.connect():
                    for source in self.sources.values():   # the bus may have restarted: tell it again
                        if pub is self.traffic:
                            source.republish()
                        elif hasattr(source, "restate"):
                            source.restate()
            socks = [p.sock for p in (self.traffic, self.control) if p.connected]
            timeout = min([p.wait() for p in (self.traffic, self.control) if not p.connected] or [30])
            readable = select.select(socks, [], [], max(timeout, 0.5))[0] if socks else []
            if not socks:
                select.select([], [], [], max(timeout, 0.5))
            for pub in (self.traffic, self.control):
                if pub.connected and pub.sock in readable:
                    pub.read()
        return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--traffic", default=SOCKET)
    ap.add_argument("--state", default=None)
    a = ap.parse_args(argv)
    conn = db.connect_readonly()
    try:
        installed = set(db.installed_components(conn))
    finally:
        conn.close()
    host = Host(a.traffic, a.state, recorder=Recorder())
    host.load(installed)
    if not host.sources:
        print(f"{NAME}: no traffic source is installed", flush=True)
    return host.run()


if __name__ == "__main__":
    sys.exit(main())
