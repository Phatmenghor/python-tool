#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

BRANCH="$(git rev-parse --abbrev-ref HEAD)"

echo "=== Pulling latest changes from origin/$BRANCH ==="
git pull --rebase --autostash origin "$BRANCH"
echo "Done: up to date with origin/$BRANCH"
