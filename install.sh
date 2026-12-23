#!/bin/sh
# One line, never changed: the installer's logic lives in src/oasis/cli/install.py.
exec python3 "$(dirname "$0")/src/oasis/cli/install.py" "$@"
