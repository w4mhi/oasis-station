"""DIAG's FOLLOW: a service's journal as it is written, for one browser.

A long-lived stream never holds one of oasis-web's threads, so it is read
here: `journalctl -f` as the operator, one process per follower, ended when
the browser goes. Lines leave masked (common/diag.py), as the ones oasis-web
reads do.
"""
import asyncio
import json
import shutil

from oasis.common import diag

MAX_FOLLOWERS = 4               # a journalctl each: a page follows one service at a time
LINE_LIMIT = 1024 * 1024        # one entry; a longer one is skipped


def command(units):
    """New lines only: what was written before is oasis-web's to read."""
    argv = ["journalctl", "--no-pager", "-o", "json", "-f", "-n", "0"]
    for unit in units:
        argv += ["-u", unit]
    return argv


async def start(units):
    """The following process, or None when this machine has no journal to read."""
    argv = command(units)
    if shutil.which(argv[0]) is None:
        return None
    try:
        return await asyncio.create_subprocess_exec(
            *argv, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL, limit=LINE_LIMIT)
    except OSError:
        return None


async def stop(proc):
    if proc.returncode is None:
        try:
            proc.kill()
        except ProcessLookupError:
            pass
    try:
        await asyncio.wait_for(proc.wait(), 2)      # never held by a pipe something else keeps open
    except asyncio.TimeoutError:
        pass


def line(raw, units):
    """One line of journalctl's output as DIAG's journal line, or None."""
    try:
        entry = json.loads(raw)
    except ValueError:
        return None
    return diag.journal_line(entry, units) if isinstance(entry, dict) else None
