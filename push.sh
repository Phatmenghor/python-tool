#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

BRANCH="$(git rev-parse --abbrev-ref HEAD)"
MSG="${1:-Update $(date '+%Y-%m-%d %H:%M:%S')}"

echo "=== Pushing all changes to origin/$BRANCH ==="
git status -s

git add -A

if git diff --cached --quiet; then
  echo "No new changes to commit."
else
  git commit -m "$MSG"
fi

git push origin "$BRANCH"
echo "Done: pushed to origin/$BRANCH"
