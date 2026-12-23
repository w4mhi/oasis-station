"""A Winlink connect, logged as it starts with who started it (station access,
step 5): RADIO's call (oasis-web) and Pat's own screen (its gate). How the
session went is winlink.session, from Pat's own log (sessions.py). A message
queued in Pat's outbox (a form, NET LOGGER) is winlink.queued, with who queued it."""
import re

from oasis.state import client

TOPIC = "winlink.connect"


def record(source, to, hz, by):
    data = {"to": str(to or "?")[:32], "by": str(by or "?")[:60], "syslog": "winlink.syslog.connect"}
    if isinstance(hz, int) and hz > 0:
        data.update(hz=hz, mhz=f"{hz / 1e6:.3f}", syslog="winlink.syslog.connect_freq")
    return client.publish_once(source, TOPIC, data)


def field(multipart, name):
    """One text field of a multipart body (Pat's message form), or ''."""
    m = re.search(rb'name="' + re.escape(name.encode()) + rb'"\r?\n(?:[^\r\n]+\r?\n)*\r?\n(.*?)\r?\n--', multipart, re.S)
    return m.group(1).decode("utf-8", "replace").strip() if m else ""


def queued(source, body, by):
    data = {"to": field(body, "to")[:80] or "?", "subject": field(body, "subject")[:80],
            "by": str(by or "?")[:60], "syslog": "winlink.syslog.queued"}
    return client.publish_once(source, "winlink.queued", data)
