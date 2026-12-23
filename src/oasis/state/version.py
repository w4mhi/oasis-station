"""oasis-state says which version of the code is on disk (state.version,
retained), so a page left open across a deploy can say it runs the old one.
inotify on the package's folder (no polling); off Linux it is said once.
"""
import asyncio
import os

from oasis.common import paths, version
from oasis.state.jobs import _inotify

SETTLE_S = 5          # a deploy's files land together: read once they have


def event(state):
    """[the retained state.version], or [] when it says nothing new."""
    data = {"version": version.on_disk()}
    last = state.retained.get("state.version")
    return [] if last and last["data"] == data else [state._event("state.version", data, "oasis-state")]


async def watch(state, broadcast):
    fd = _inotify(str(paths.package_files()))
    broadcast(event(state))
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
            landed.clear()
            await asyncio.sleep(SETTLE_S)
            if not landed.is_set():
                broadcast(event(state))
    finally:
        loop.remove_reader(fd)
        os.close(fd)
