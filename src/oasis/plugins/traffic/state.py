"""The traffic bus's state: the latest value of every station heard, and
nothing else. No history (a recorder is a subscriber with its own store), no
calls, no hardware: what bus server needs of a state, the traffic way."""
from datetime import datetime, timezone

from oasis.state.core import CallError       # the bus server answers this one with the reason

PREFIX = "traffic."
LEVELS = ("info", "warning", "error")


class TrafficState:
    def __init__(self):
        self.seq = 0
        self.retained = {}          # topic -> the latest envelope of a station heard now
        self.clients = {}
        self.conn = None            # nothing stored

    def _event(self, topic, data, source, level="info", retained=True):
        self.seq += 1
        env = {"seq": self.seq, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "topic": topic,
               "source": source, "level": level, "logged": False, "retained": retained, "data": data}
        if retained:
            self.retained[topic] = env
        return env

    def start(self):
        return []

    def accepts(self, topic):
        return isinstance(topic, str) and topic.startswith(PREFIX) and len(topic) <= 128

    def relay(self, topic, data, source, level=None):
        """A station heard, or gone: {"gone": true} deletes its retained value
        and tells every subscriber once."""
        if isinstance(data, dict) and data.get("gone"):
            self.retained.pop(topic, None)
            return [self._event(topic, {"gone": True}, source, retained=False)]
        return [self._event(topic, data, source, level if level in LEVELS else "info")]

    def detect(self, data, source):
        return []                   # no hardware here

    def call(self, name, args, source):
        raise CallError("state.unknown_call", name=name)

    def client(self, name, connected):
        n = self.clients.get(name, 0) + (1 if connected else -1)
        if n > 0:
            self.clients[name] = n
        else:
            self.clients.pop(name, None)
        if not connected and name not in self.clients:
            # The sources went: what they said is no longer known to be heard.
            gone = [t for t, env in self.retained.items() if env["source"] == name]
            return [self.relay(t, {"gone": True}, name)[0] for t in gone]
        return []

    def browser(self, connected):
        return []

    def system_status(self, data):
        return []
