#!/usr/bin/env bash
set -euo pipefail

project="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$project"

if [[ ! -x .venv/bin/python ]]; then
    interpreter=''
    for candidate in python3.12 python3 python3.13 python3.14 python3.11 python3.10; do
        if command -v "$candidate" >/dev/null 2>&1 &&
           "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then
            interpreter="$candidate"
            break
        fi
    done
    if [[ -z "$interpreter" ]]; then
        printf '%s\n' 'Shadow Android Controller requires Python 3.10 or newer.' >&2
        exit 1
    fi
    "$interpreter" -m venv .venv
fi

python="$project/.venv/bin/python"
if ! "$python" -c 'import PySide6.QtWidgets, psutil' >/dev/null 2>&1; then
    printf '%s\n' 'Installing Shadow Android Controller dependencies…'
    if ! "$python" -m pip --retries 1 install -r requirements.txt; then
        selected=''
        for fallback in "$python" "$project/../shadow_downloader/.venv/bin/python"; do
            if [[ -x "$fallback" ]] &&
               "$fallback" -c 'import sys; from PySide6 import QtCore, QtWidgets; sys.exit(sys.version_info < (3, 10) or tuple(map(int, QtCore.qVersion().split(".")[:2])) < (6, 8))' >/dev/null 2>&1; then
                selected="$fallback"
                break
            fi
        done
        if [[ -z "$selected" ]]; then
            printf '%s\n' 'PySide6 is unavailable. Connect to the package index and run start.sh again.' >&2
            exit 1
        fi
        python="$selected"
        printf '%s\n' 'Starting with the available Qt environment. Some host metrics may be unavailable.' >&2
    fi
fi

exec "$python" "$project/main.py" "$@"
