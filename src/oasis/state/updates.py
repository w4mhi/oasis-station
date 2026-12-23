"""oasis-state says how many installed features have an update (state.updates,
retained), so every page shows UPDATES without asking. Looked at when it
starts, when a job is recorded (an install, the nightly check: state/jobs.py)
and when oasis-web asks (updates.look: a Setup read). A change of the list is
history (state.updates_changed).
"""
import asyncio
import json

from oasis.common import features, updates

SOURCE = "oasis-state"
SETTLE_S = 2.0        # several jobs recorded together: one look


def _last_logged(conn):
    row = conn.execute("SELECT data FROM event WHERE topic = 'state.updates_changed' ORDER BY id DESC LIMIT 1").fetchone()
    try:
        return json.loads(row[0]).get("features") if row else None
    except ValueError:
        return None


def events(state, rows):
    """[state.updates when it changed, state.updates_changed when the list is
    another than the last one history holds (a restart says nothing twice)]."""
    ids = sorted(updates.by_feature(rows))
    data = {"count": len(ids), "features": ids}
    last = state.retained.get("state.updates")
    if last and last["data"] == data:
        return []
    before = last["data"]["features"] if last else (_last_logged(state.conn) or [])
    out = [state._event("state.updates", data, SOURCE)]
    if ids != before:
        out.append(state._event("state.updates_changed", {"features": ids}, SOURCE))
    return out


async def look(state):
    """The pins from the ledger (this thread: the connection is its own), apt asked in another."""
    installed = features.installed(state.conn)
    packages = await asyncio.to_thread(updates.packages, installed)
    return events(state, updates.pins(state.conn) + packages)


async def watch(state, broadcast):
    asked = asyncio.Event()
    state.look_updates = asked.set
    while True:
        try:
            broadcast(await look(state))
        except Exception as exc:                      # a failed look is tried again at the next ask
            print(f"oasis-state: looking for updates: {exc!r}", flush=True)
        await asked.wait()
        await asyncio.sleep(SETTLE_S)
        asked.clear()
