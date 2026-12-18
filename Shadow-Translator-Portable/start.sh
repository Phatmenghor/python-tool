#!/bin/sh
set -eu
cd "$(dirname "$0")"
export PATH="/usr/local/bin:/opt/homebrew/bin:$HOME/.docker/bin:$PATH"
command -v docker >/dev/null || { echo "Install Docker Desktop or Docker Engine with Compose first."; exit 1; }
if ! docker info >/dev/null 2>&1 && [ "$(uname)" = Darwin ]; then
    open -a Docker
    for attempt in $(seq 1 90); do
        if docker info >/dev/null 2>&1; then break; fi
        sleep 2
    done
fi
docker info >/dev/null
mkdir -p input output
docker compose config --quiet
if docker image inspect shadow_translator_docker-app-tts:latest >/dev/null 2>&1; then
    export SHADOW_ENGINE=shadow_translator_docker-app-tts:latest
fi
docker compose build translator
docker compose up -d --wait ollama
docker compose exec -T ollama ollama show qwen3:8b >/dev/null 2>&1 || docker compose exec -T ollama ollama pull qwen3:8b
docker compose up -d --wait --wait-timeout 5400 translator || { docker compose logs --tail=40 translator; exit 1; }
password=$(docker compose exec -T translator cat /tmp/vnc-password)
url="http://127.0.0.1:6080/vnc.html#autoconnect=true&resize=scale&password=$password"
case "$(uname)" in
    Darwin) open "$url" ;;
    *) if command -v xdg-open >/dev/null; then xdg-open "$url"; else echo "$url"; fi ;;
esac
