"""oasis-state records the root worker's finished jobs as they finish.

oasis-web recorded them only when a Setup page asked or it started, so a job
nobody watched (a refresh after an update) stayed unrecorded: its plugin kept
the old version in the ledger, its services waited for their fresh ladder, and
the next oasis-web start queued the same refresh again. inotify on the queue
folder says when a result lands (no polling); oasis-web still records too, for
when oasis-state is down (recording is idempotent).
"""
import asyncio
import ctypes
import ctypes.util
import os

from oasis.common import features, jobs

SOURCE = "oasis-state"
IN_CLOSE_WRITE, IN_MOVED_TO = 0x8, 0x80
SETTLE_S = 0.5


def record(state):
    """Record what finished; the events it causes (the same as oasis-web's
    api_setup.record_finished, but inside oasis-state)."""
    reboots, recorded = [], []
    changed = features.record_finished(state.conn, on_reboot=reboots.append, on_recorded=recorded.append)
    events = []
    if changed:
        events += state.call("plugins.reload", {}, SOURCE)[1]
    for feature in reboots:
        events += state.call("reboot_needed", {"feature": feature}, SOURCE)[1]
    for feature in dict.fromkeys(f for f in recorded if f):
        events += state.call("plugins.done", {"feature": feature}, SOURCE)[1]
    if recorded and state.look_updates:
        state.look_updates()                          # an install or the nightly check ended
    return events


def _inotify(directory):
    """An inotify fd on directory, or None (off Linux, or no libc)."""
    try:
        libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
        fd = libc.inotify_init1(os.O_NONBLOCK)
        if fd < 0:
            return None
        if libc.inotify_add_watch(fd, str(directory).encode(), IN_CLOSE_WRITE | IN_MOVED_TO) < 0:
            os.close(fd)
            return None
        return fd
    except (OSError, AttributeError):
        return None


async def watch(state, broadcast):
    """Record at start (what finished while oasis-state was down), then on every
    result the worker writes. The watch exists before the first look."""
    q = jobs.queue_dir()
    try:
        q.mkdir(parents=True, exist_ok=True)
    except OSError:
        return
    # The watch first, then the first look: a result landing between them is
    # seen by one or the other (the audit, 2026-10-08: the other way round, one
    # landing in the gap waited for the next).
    fd = _inotify(q)
    broadcast(record(state))
    if fd is None:
        return
    loop = asyncio.get_running_loop()
    landed = asyncio.Event()

    def readable():
        try:
            os.read(fd, 65536)
        except OSError:
            pass
        landed.set()

    loop.add_reader(fd, readable)
    try:
        while True:
            await landed.wait()
            await asyncio.sleep(SETTLE_S)            # a job's files land together: one look
            landed.clear()
            try:
                broadcast(record(state))
            except Exception as exc:                  # a failed look is retried at the next result
                print(f"oasis-state: recording jobs: {exc!r}", flush=True)
    finally:
        loop.remove_reader(fd)
        os.close(fd)
