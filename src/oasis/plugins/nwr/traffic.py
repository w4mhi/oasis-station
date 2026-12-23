"""NWR's traffic source (manifest "traffic"): every SAME alert oasis-nwr
decodes, onto the traffic bus as traffic.nwr.<id>, kept there while it is in
force and {"gone": true} at its purge time (one timer per alert, no sweep).
The recorder keeps it 72 h; WEATHER shows it (TRAFFIC lists only stations).

No polling: oasis-nwr writes each decoded header to its socket as it is
heard; this listens there. SAME sends every message three times: the id is
the message (originator, event, areas, issue time), so a repeat is the same
alert, and so is the same alert after a restart.

An acknowledgement (the nwr.ack call, station-wide) is a field of the alert,
published again, so it reaches every page and the recorder like the alert.
nwr.alerts on oasis-state counts what waits for the operator (WEATHER's tab
tag), so no other page opens the traffic bus to know it.
At start the alerts of the last 72 h are read back from the recorder: an
acknowledged alert stays acknowledged, one in force is published again.
"""
import hashlib
import json
import os
import socket
import threading
import time

from oasis.plugins.nwr import same
from oasis.plugins.traffic import recorder

SOURCE = "nwr"
SOCKET_ENV = "OASIS_NWR_SOCKET"
DEFAULT_SOCKET = "/run/oasis-nwr/same.sock"
RETRY_S = 5
# A suspect clock cannot date the alert, so it is held for this long from
# when it was heard (old oasis's map: realistic watch and warning lifetimes).
SUSPECT_HOLD_S = 6 * 3600


def socket_path():
    """oasis-nwr's header socket (its unit's RuntimeDirectory)."""
    return os.environ.get(SOCKET_ENV) or DEFAULT_SOCKET


def alert_id(p):
    key = "|".join([p["org"], p["event"], ",".join(sorted(p["areas"])), p["issued"]])
    return hashlib.sha1(key.encode()).hexdigest()[:12]


def row(p, now, tbl=None):
    """The alert as WEATHER draws it and the recorder keeps it."""
    issued, expires, suspect = same.times(p["issued"], p["purge"], now)
    areas = [same.area(a, tbl) for a in p["areas"]]
    placed = next((a for a in areas if a["lat"] is not None), {})
    return {"id": alert_id(p), "source": SOURCE, "via": SOURCE, "type": "alert", "call": p["event"],
            "event": p["event"], "event_name": same.event_name(p["event"], tbl), "org": p["org"],
            "org_name": same.org_name(p["org"], tbl), "station": p["station"],
            "informational": same.informational(p["event"], tbl), "areas": areas,
            "issued": issued, "expires": expires, "clock_suspect": suspect, "heard_at": round(now, 1),
            "lat": placed.get("lat"), "lon": placed.get("lon"), "raw": p["raw"], "acked_at": None,
            "comment": same.event_name(p["event"], tbl)}


def ends(r):
    """When the alert stops being in force."""
    return r["heard_at"] + SUSPECT_HOLD_S if r.get("clock_suspect") or r.get("expires") is None else r["expires"]


def topic(aid):
    return f"traffic.{SOURCE}.{aid}"


SUMMARY = "nwr.alerts"


class Source:
    calls = ("nwr.ack",)

    def __init__(self, publish, start=True, clock=time.time, timer=threading.Timer):
        self.publish, self.clock, self.timer = publish, clock, timer
        self.alerts, self.timers, self.lock = {}, {}, threading.Lock()
        if start:
            self.restore(recorder.connect_readonly())
            threading.Thread(target=self._listen, daemon=True, name="nwr-headers").start()

    def restore(self, conn):
        """The alerts of the last 72 h, from the recorder."""
        if conn is None:
            return
        try:
            rows = conn.execute("SELECT data FROM heard WHERE source = ?", (SOURCE,)).fetchall()
        finally:
            conn.close()
        with self.lock:
            for (data,) in rows:
                r = json.loads(data)
                self.alerts.setdefault(r["id"], r)
        self.republish()

    def republish(self):
        now = self.clock()
        with self.lock:
            live = [r for r in self.alerts.values() if ends(r) > now]
        for r in live:
            self._send(r)
        self.restate()

    def restate(self):
        now = self.clock()
        with self.lock:
            alerts = list(self.alerts.values())
        self.publish(SUMMARY, {"unacked": sum(r.get("acked_at") is None for r in alerts),
                               "in_force": sum(ends(r) > now and not r.get("informational") for r in alerts)})

    def _send(self, r):
        self.publish(topic(r["id"]), r)
        with self.lock:
            old = self.timers.pop(r["id"], None)
            if old is not None:
                old.cancel()
            t = self.timer(max(0.0, ends(r) - self.clock()), self._expire, (r["id"],))
            t.daemon = True
            self.timers[r["id"]] = t
        t.start()

    def _expire(self, aid):
        with self.lock:
            self.timers.pop(aid, None)
        self.publish(topic(aid), {"gone": True})
        self.restate()

    def feed(self, line):
        p = same.parse(line)
        if p is None:
            return None
        aid, now = alert_id(p), self.clock()
        with self.lock:
            if aid in self.alerts:
                return None                          # the second and third transmission
            edge = now - recorder.RETAIN_H * 3600
            self.alerts = {k: v for k, v in self.alerts.items() if v["heard_at"] >= edge}
            r = self.alerts[aid] = row(p, now)
        self._send(r)
        self.restate()
        # Owed: speaking a watched alert aloud, with the speech redesign (decided 2026-10-02).
        return r

    def handle(self, call, args, source):
        from oasis.state.client import Refused
        if call != "nwr.ack":
            raise Refused("state.unknown_call", name=call)
        ids = args.get("ids")
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
            raise Refused("nwr.bad_ack")
        now, done = self.clock(), []
        with self.lock:
            for aid in ids:
                r = self.alerts.get(aid)
                if r is not None and r.get("acked_at") is None:
                    r["acked_at"] = round(now, 1)
                    done.append(dict(r))
        for r in done:
            if ends(r) > now:
                self._send(r)
            else:                                    # over: recorded acknowledged, still over
                self.publish(topic(r["id"]), r)
                self.publish(topic(r["id"]), {"gone": True})
        self.restate()
        return {"acked": [r["id"] for r in done]}

    def _listen(self):
        while True:
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                    s.connect(socket_path())
                    for line in s.makefile("r", encoding="ascii", errors="replace"):
                        self.feed(line)
            except OSError:
                pass                                 # oasis-nwr not running: nothing is being heard
            time.sleep(RETRY_S)
