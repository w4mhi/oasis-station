"""run-portable: OASIS on any computer, from its stick (decided 2026-09-30).

The base with no services: the tools, the handbook and library, the net logger
and the country pack, served by waitress on this computer only. Set by
cli/portable.py through the environment; the server then offers only what runs
without a service (layout.json's "portable" marks), starts no job and opens no
link to oasis-state, which is not there.
"""
import os

ENV = "OASIS_PORTABLE"
USER_DIR_ENV = "OASIS_USER_DIR"     # the stick's user/: the operator's files, read in place


def on():
    return os.environ.get(ENV) == "1"
