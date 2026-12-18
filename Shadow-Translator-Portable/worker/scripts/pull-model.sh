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
if [ "${SHADOW_USE_CACHE:-0}" = 1 ] && ollama show "$OLLAMA_MODEL" >/dev/null 2>&1; then
  echo "Using installed $OLLAMA_MODEL"
  exit 0
fi
exec ollama pull "$OLLAMA_MODEL"
