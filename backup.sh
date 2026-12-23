#!/bin/sh
# One line, never changed: the backup's logic lives in src/oasis/cli/backup.py.
exec python3 "$(dirname "$0")/src/oasis/cli/backup.py" "$@"
