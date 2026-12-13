#!/bin/sh
set -eu
if [ -z "${OLLAMA_MODEL:-}" ]; then
  exit 0
fi
tag=$(printf '%s' "${OLLAMA_MODEL##*/}" | tr '[:upper:]' '[:lower:]')
case "$tag" in
  *:cloud|*-cloud) echo "Choose a local Qwen model." >&2; exit 1 ;;
  qwen|qwen[0-9]*|qwen:*|qwen.*|qwen-*) ;;
  *) echo "Only local Qwen models are supported." >&2; exit 1 ;;
esac
exec ollama pull "$OLLAMA_MODEL"
