#!/bin/sh
set -eu
if [ -z "${OLLAMA_MODEL:-}" ]; then
  exit 0
fi
case "$OLLAMA_MODEL" in
  *:cloud|*-cloud) echo "Choose a local Ollama model." >&2; exit 1 ;;
esac
exec ollama pull "$OLLAMA_MODEL"
