"""The gateway's sessions in SYSLOG. Runs in oasis-detect (manifest
"provides"): follows rmsgw's lines in the journal and publishes one logged
rmsgw.session per finished connection. rmsgw logs bytes, not messages:

  Login <caller> on <port> connected to <cms>
  Logout <caller> tx:<bytes> rx:<bytes> <seconds>s <rate> Bytes/s (<code>)

One rmsgw process per connection, so a Login and its Logout share a PID."""
import json
import re
import subprocess
import threading
import time

TOPIC = "rmsgw.session"
RETRY_S = 60
LOGIN = re.compile(r"^Login\s+(?P<caller>\S+)\s+on\s+(?P<port>\S+)\s+connected to\s+(?P<cms>\S+)")
LOGOUT = re.compile(r"^Logout\s+(?P<caller>\S+)\s+tx:(?P<tx>\d+)\s+rx:(?P<rx>\d+)\s+(?P<s>[\d.]+)s\s+"
                    r"[\d.]+ Bytes/s\s+\((?P<code>-?\d+)\)")
JOURNAL = ["journalctl", "-f", "-o", "json", "-n", "0", "SYSLOG_IDENTIFIER=rmsgw"]


class Parser:
    """Journal records in, finished sessions out."""

    def __init__(self):
        self.open = {}                  # pid -> its Login

    def feed(self, record):
        msg = record.get("MESSAGE")
        if not isinstance(msg, str):
            return None
        msg, pid = msg.strip(), record.get("_PID")
        m = LOGIN.match(msg)
        if m:
            self.open[pid] = m.groupdict()
            return None
        m = LOGOUT.match(msg)
        if not m:
            return None
        login = self.open.pop(pid, {})
        return {"caller": m["caller"], "port": login.get("port"), "cms": login.get("cms"), "tx": int(m["tx"]),
                "rx": int(m["rx"]), "seconds": round(float(m["s"]), 1), "code": int(m["code"])}


def parse(records):
    p = Parser()
    return [s for s in (p.feed(r) for r in records) if s]


def event(session):
    """(data, level) for SYSLOG: data["syslog"] is the text's key."""
    if session["code"] == 0:
        return dict(session, syslog="rmsgw.syslog.session"), "info"
    return dict(session, syslog="rmsgw.syslog.session_failed"), "warning"


class Sessions:
    """The provider: a thread on `journalctl -f`, started again a minute after it ends."""

    def __init__(self, kinds, publish, watcher=None, start=True):
        self.publish, self.parser = publish, Parser()
        if start:
            threading.Thread(target=self._run, daemon=True, name="rmsgw-sessions").start()

    def handle(self, call, args, source):
        from oasis.state.client import Refused
        raise Refused("state.unknown_call", name=call)

    def republish(self):
        pass                            # nothing retained: sessions are history

    def take(self, record):
        session = self.parser.feed(record)
        if session:
            data, level = event(session)
            self.publish(TOPIC, data, level)

    def _run(self):
        said = False
        while True:
            try:
                with subprocess.Popen(JOURNAL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True) as p:
                    for line in p.stdout:
                        try:
                            self.take(json.loads(line))
                        except ValueError:
                            continue
            except OSError as exc:
                if not said:
                    print(f"oasis-detect: rmsgw sessions: {exc!r}", flush=True)
                    said = True
            time.sleep(RETRY_S)
