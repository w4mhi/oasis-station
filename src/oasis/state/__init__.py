"""oasis-state: the state service and event bus (specs/2026-10-01-oasis-state-spec.md).

The system domain's owner: the only writer of the hardware tables and the event
history, the holder of the live picture, the carrier of events. core.py is the
logic with no sockets; server.py puts the two doors on it.
"""
