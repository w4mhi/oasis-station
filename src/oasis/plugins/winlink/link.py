"""Winlink's link: whether Pat can reach a CMS over the internet. Runs in
oasis-detect (manifest "provides"); publishes winlink.link (activity).

  internet  True / False / None: NetworkManager's own connectivity, read from
            its state, never probed by OASIS (old oasis's rule: OASIS makes no
            external call). full is True; none, limited and portal are False;
            no answer is None, which is never drawn as "no internet".

Not the service's flow: Pat with no internet still runs (its UI, the outbox),
so this never makes it SILENT.

The same provider carries Winlink's audio (radio_audio.py): Direwolf's level,
the meter while the WINLINK card keeps it alive, and the test frame; and Pat's
sessions for SYSLOG (sessions.py)."""
import subprocess
import threading
import time

from oasis.plugins.winlink.radio_audio import RadioAudio
from oasis.plugins.winlink.sessions import Sessions

TOPIC = "winlink.link"
POLL_S = 30
HEARTBEAT_S = 300
INTERNET = {"full": True, "none": False, "limited": False, "portal": False}


def internet(run=subprocess.run):
    try:
        r = run(["nmcli", "-t", "-f", "CONNECTIVITY", "general"], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    return INTERNET.get(r.stdout.strip().lower())


def measure():
    return {"internet": internet()}


class Link:
    """The provider: look every POLL_S, publish on change and every HEARTBEAT_S."""

    def __init__(self, kinds, publish, watcher=None, measure=measure, start=True, radio=None, sessions=None):
        self.publish, self.measure = publish, measure
        self.radio = radio or RadioAudio(publish, start=start)
        self.sessions = sessions or Sessions(publish, start=start)
        self.last, self.sent_at = None, None
        self.lock = threading.Lock()
        if start:
            threading.Thread(target=self._run, daemon=True, name="winlink-link").start()

    def handle(self, call, args, source):
        if call == "winlink.meter":
            return self.radio.keepalive()
        if call == "winlink.test_transmit":
            return self.radio.test_transmit((args or {}).get("by"))
        from oasis.state.client import Refused
        raise Refused("state.unknown_call", name=call)

    def republish(self):
        with self.lock:
            self.sent_at = None
        self.tick()
        self.radio.republish()

    def tick(self, now=None):
        now = time.monotonic() if now is None else now
        data = self.measure()
        with self.lock:
            if data != self.last or self.sent_at is None or now - self.sent_at >= HEARTBEAT_S:
                self.last, self.sent_at = data, now
                self.publish(TOPIC, data)

    def _run(self):
        while True:
            try:
                self.tick()
            except Exception as exc:
                print(f"oasis-detect: winlink link: {exc!r}", flush=True)
            time.sleep(POLL_S)
