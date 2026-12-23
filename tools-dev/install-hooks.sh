#!/bin/sh
# Install the repo's git hooks. Run once per clone.
set -e
root="$(git rev-parse --show-toplevel)"
install -m 0755 "$root/tools-dev/pre-commit" "$root/.git/hooks/pre-commit"
echo "installed .git/hooks/pre-commit"
