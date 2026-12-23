#!/bin/sh
# run-portable (Linux; macOS through run-portable.command). This stick's Python for
# this system is unpacked into a temporary folder, removed when OASIS stops: nothing
# stays on the computer. The logic is src/oasis/cli/portable.py.
set -u
here="$(cd "$(dirname "$0")" && pwd)"
case "$(uname -s)-$(uname -m)" in
  Linux-x86_64) target=x86_64-unknown-linux-gnu ;;
  Linux-aarch64|Linux-arm64) target=aarch64-unknown-linux-gnu ;;
  Darwin-x86_64) target=x86_64-apple-darwin ;;
  Darwin-arm64) target=aarch64-apple-darwin ;;
  *) echo "OASIS portable has no Python for $(uname -s) $(uname -m)."; exit 2 ;;
esac
archive="$here/bundle/python/$target.tar.gz"
if [ ! -f "$archive" ]; then
  # A development checkout has no bundle: the computer's own python3, if any.
  command -v python3 >/dev/null 2>&1 || { echo "No Python for this computer on the stick ($archive)."; exit 2; }
  exec python3 "$here/src/oasis/cli/portable.py"
fi
tmp="$(mktemp -d "${TMPDIR:-/tmp}/oasis-portable.XXXXXX")" || exit 1
trap 'rm -rf "$tmp"' EXIT
trap 'exit 130' INT TERM HUP
echo "Unpacking Python for this computer..."
tar -xzf "$archive" -C "$tmp" || exit 1
"$tmp/python/bin/python3" "$here/src/oasis/cli/portable.py"
