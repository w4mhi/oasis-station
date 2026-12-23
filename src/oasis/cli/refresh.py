"""The data pass, run by oasis-refresh.timer every 30 minutes (and 5 after
boot), as the operator: whatever dataset is old is refreshed while the
internet is up; a large one waits on a metered link (common/datasets.py).
Once a day it also queues the check for updates (common/updates.py).
Then the DATA card is told to read again.

    python -m oasis.cli.refresh            # what the timer runs
"""
import sys

from oasis.common import datasets, updates
from oasis.state import client


def main():
    is_online, is_metered = datasets.online(), datasets.metered()
    attempts = datasets.run_pass(is_online=is_online, is_metered=is_metered)
    try:
        updates.run_check(is_online=is_online, is_metered=is_metered)      # once a day: apt's lists (the root worker)
    except Exception as exc:        # the datasets' pass and the DATA card never wait on it
        print(f"refresh: the check for updates failed: {exc}")
    try:
        client.call("data.changed", {}, source="oasis-refresh", timeout=2.0)
    except (client.StateUnavailable, client.StateRefused):
        pass
    return 0 if all(a.get("ok", True) for a in attempts or []) else 1


if __name__ == "__main__":
    sys.exit(main())
