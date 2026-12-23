#!/bin/sh
# run-portable (macOS): a double-click opens this in Terminal; run-portable.sh does the work.
# The first time, macOS may refuse a script from a USB stick: right-click, Open, once.
cd "$(dirname "$0")" || exit 1
sh ./run-portable.sh
status=$?
if [ "$status" -ne 0 ] && [ "$status" -ne 130 ]; then
  printf '\nPress Return to close this window.'
  read -r _
fi
exit "$status"
