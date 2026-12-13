#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

case "${1:-downloader}" in
  downloader)
    project="$root/shadow_downloader"
    imports='import PySide6, yt_dlp, requests, PIL'
    ;;
  translator)
    project="$root/shadow_translator"
    imports='import PySide6, faster_whisper, deep_translator, edge_tts, openai'
    ;;
  -h|--help)
    printf 'Usage: %s [downloader|translator]\n' "$0"
    exit 0
    ;;
  *)
    printf 'Usage: %s [downloader|translator]\n' "$0" >&2
    exit 2
    ;;
esac

cd "$project"
if [[ ! -x .venv/bin/python ]]; then
  interpreter=''
  for candidate in python3.12 python3.11 python3; do
    if command -v "$candidate" >/dev/null 2>&1 &&
       "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
      interpreter="$candidate"
      break
    fi
  done
  if [[ -z "$interpreter" ]]; then
    printf 'Shadow requires Python 3.11 or newer.\n' >&2
    exit 1
  fi
  "$interpreter" -m venv .venv
fi

if ! .venv/bin/python -c "$imports" >/dev/null 2>&1; then
  printf 'Installing dependencies for %s…\n' "${project##*/}"
  .venv/bin/python -m pip install -r requirements.txt
fi

exec .venv/bin/python main.py
