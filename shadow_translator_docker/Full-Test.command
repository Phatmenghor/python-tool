#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
export PATH="/usr/local/bin:/opt/homebrew/bin:$HOME/.docker/bin:$PATH"
if [[ "${1:-}" != "--awake" ]]; then
    exec /usr/bin/caffeinate -i /bin/bash "$PWD/Full-Test.command" --awake
fi
umask 077
source_file="$(cd ../downloads/translator-test && pwd)/Mr-Dongguo-1955.webm"
[[ -s "$source_file" ]] || { echo "Missing $source_file"; exit 1; }
py="$PWD/../shadow_translator/.venv/bin/python"
mkdir -p output
run=$(mktemp -d "$PWD/output/full-$(date +%Y%m%d-%H%M%S)-XXXXXX")
echo "Test folder: $run"
exec > >(tee -a "$run/run.log") 2>&1
compose() { docker compose -f docker-compose.yml -f docker-compose.tts.yml "$@"; }
if ! docker info >/dev/null 2>&1; then
    open -a Docker
    for i in {1..90}; do
        if docker info >/dev/null 2>&1; then break; fi
        sleep 2
    done
fi
docker info >/dev/null
active=$(docker ps -q --filter label=com.docker.compose.project=shadow_translator_docker --filter label=com.docker.compose.service=app)
if [[ -n "$active" ]]; then
    echo "Translator workers are active. Finish or cancel those jobs before running this test."
    exit 1
fi
# Archive only the specific previous Downloads export and translator log.
old="$HOME/Downloads/translated"
if [[ -d "$old" && ! -L "$old" ]]; then
    for f in "$old/shadow-translator.log" "$old/%E4%B8%9C%E9%83%AD%E5%85%88%E7%94%9F_1955.webm.hard-km.mp4"; do
        if [[ -f "$f" && ! -L "$f" ]]; then
            mkdir -p "$run/previous"
            mv "$f" "$run/previous/"
        fi
    done
fi
(cd ../shadow_translator && QT_QPA_PLATFORM=offscreen "$py" -m pytest -q)
./start.sh check
./start.sh verify
compose up -d --wait ollama
if ! compose exec -T ollama ollama show qwen3:8b >/dev/null; then
    compose exec -T ollama ollama pull qwen3:8b
fi
compose run --rm --no-deps -T khmer-tts-init
trap 'compose logs --tail=200 ollama > "$run/ollama.log" 2>&1 || true' EXIT
compose run --rm --no-deps -T -v "$(dirname "$source_file"):/input:ro" -v "$run:/qa" \
    -e SHADOW_OFFLINE_KHMER_TTS=only -e SHADOW_NARRATION_CACHE=/qa/voice \
    -e SHADOW_QWEN_TIMEOUT=360 -e SHADOW_DUCK_ORIGINAL=1 \
    app python -u -m scripts.full_video_test "$source_file"
echo "Finished. See $run/validation.json"
open "$run"
compose logs --tail=200 ollama > "$run/ollama.log" 2>&1 || true
trap - EXIT
export SHADOW_TRANSLATOR_DOCKER_PROJECT="$PWD" SHADOW_TRANSLATOR_QWEN_MODEL=qwen3:8b
"$py" ../shadow_translator/main.py
