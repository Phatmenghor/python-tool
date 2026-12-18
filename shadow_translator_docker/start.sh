#!/bin/sh
set -eu

project_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$project_dir"

usage() {
    cat <<'HELP'
Usage: ./start.sh [start|check|verify|logs|status|stop|pull-model] [--gpu]

  start       Verify, start Docker and open the native desktop app (default)
  check       Validate all Compose configurations, run host tests
  verify      Validate Compose, build, run tests and smoke-test a temporary container
  logs        Follow the app, Ollama and initializer logs
  status     Show service status
  stop        Stop the stack and retain outputs, caches and models
  pull-model  Pull the Ollama model configured in .env
  --gpu       Enable NVIDIA GPU support for Ollama
HELP
}

action=${1:-start}
if [ "$#" -gt 0 ]; then shift; fi
case "$action" in
    -h|--help|help) usage; exit 0 ;;
    start|check|verify|logs|status|stop|pull-model) ;;
    *) usage >&2; exit 2 ;;
esac

gpu=0
for option in "$@"; do
    case "$option" in
        --gpu) gpu=1 ;;
        *) usage >&2; exit 2 ;;
    esac
done

command -v docker >/dev/null 2>&1 || {
    printf '%s\n' "Docker was not found. Install and start Docker Desktop." >&2
    exit 1
}
docker compose version >/dev/null

compose() {
    if [ "$gpu" -eq 1 ]; then
        set -- -f docker-compose.gpu.yml "$@"
    fi
    if [ -f docker-compose.tts.yml ]; then
        set -- -f docker-compose.tts.yml "$@"
    fi
    docker compose -f docker-compose.yml "$@"
}

validate() {
    docker compose -f docker-compose.yml config --quiet
    docker compose -f docker-compose.yml -f docker-compose.gpu.yml config --quiet
    compose --profile worker config --quiet
    printf '%s\n' "Base, GPU and selected worker Compose configurations are valid."
}

verify() {
        validate
        if [ -f docker-compose.tts.yml ]; then
            docker compose -f docker-compose.yml build app
        fi
        compose build app
        compose run --rm --no-deps -T \
            -v "$project_dir/tests:/opt/shadow/tests:ro" app sh -ec '
                python -m pytest -v
                ffmpeg -filters 2>&1 | grep subtitles
                ffmpeg -encoders 2>&1 | grep libx264
                ffprobe -version
                fc-list :charset=1780 family | grep -Fq "Noto Sans Khmer"
                fc-list :charset=5982 family | grep -Fq "Noto Sans CJK"
                python -m scripts.verify_subtitle_render
                python -c "import av, faster_whisper, app.desktop_worker"
            '
}

wait_ready() {
    timeout=${SHADOW_START_TIMEOUT:-1800}
    case "$timeout" in
        ''|*[!0-9]*) printf '%s\n' "SHADOW_START_TIMEOUT must be a number of seconds." >&2; return 2 ;;
    esac
    printf '%s\n' "Waiting for a local Qwen model. The first download can take several minutes." >&2
    if ! compose run --rm --no-deps -T app python - "$timeout" <<'PYREADY'
import sys
import time
from app.translator_engine import installed_models, resolve_model

deadline = time.monotonic() + int(sys.argv[1])
last = ""
while True:
    try:
        model = resolve_model("", installed_models())
    except (OSError, RuntimeError, ValueError) as error:
        message = str(error)
        if message != last:
            print(message, file=sys.stderr, flush=True)
            last = message
        if time.monotonic() >= deadline:
            sys.exit("Startup timed out before a local Qwen model was ready.")
        time.sleep(3)
    else:
        print(model)
        break
PYREADY
    then
        compose ps -a >&2 || true
        compose logs --tail=40 >&2 || true
        return 1
    fi
}

desktop_python() {
    if [ -x ../shadow_translator/.venv/bin/python ]; then
        printf '%s\n' "$project_dir/../shadow_translator/.venv/bin/python"
    elif [ -f ../shadow_translator/.venv/Scripts/python.exe ]; then
        printf '%s\n' "$project_dir/../shadow_translator/.venv/Scripts/python.exe"
    else
        command -v python3 || command -v python
    fi
}

case "$action" in
    check)
        validate
        if [ -x .venv/bin/python ]; then
            python=.venv/bin/python
        elif [ -x ../shadow_translator/.venv/bin/python ]; then
            python=../shadow_translator/.venv/bin/python
        else
            python=python3
        fi
        "$python" -c 'import pytest' >/dev/null 2>&1 || {
            printf '%s\n' "pytest is unavailable on the host. Run ./start.sh verify to test in Docker." >&2
            exit 1
        }
        "$python" -m compileall -q app scripts
        "$python" -m pytest -v
        ;;
    verify)
        verify
        ;;
    start)
        python=$(desktop_python) || {
            printf '%s\n' "Native desktop UI requires Python and PySide6. Use your existing desktop environment." >&2
            exit 1
        }
        "$python" -c 'import PySide6' || {
            printf '%s\n' "Install PySide6 in the native desktop environment first. The media dependencies stay in Docker." >&2
            exit 1
        }
        if [ "$(uname)" = Darwin ] && ! docker info >/dev/null 2>&1; then
            open -a Docker
            attempts=60
            until docker info >/dev/null 2>&1; do
                [ "$attempts" -gt 0 ] || { echo "Docker Desktop startup timed out."; exit 1; }
                attempts=$((attempts - 1))
                sleep 2
            done
        fi
        validate
        if ! docker image inspect shadow_translator_docker-app-tts:latest >/dev/null 2>&1; then
            verify
        fi
        compose run --rm --no-deps -T app sh -ec '
            python -m scripts.desktop_fonts
            python -m scripts.verify_subtitle_render
            python -c "import av, faster_whisper, app.desktop_worker"
        '
        compose up -d --wait ollama
        compose run --rm --no-deps -T -e SHADOW_USE_CACHE=1 ollama-init
        if [ -f docker-compose.tts.yml ]; then
            if ! compose run --rm --no-deps -T khmer-tts-init; then
                printf '%s\n' 'Warning: offline Khmer voice unavailable. Subtitle translation can still run.' >&2
            fi
        fi
        qwen_model=$(wait_ready)
        printf 'Ollama ready: %s\n' "$qwen_model"
        printf '%s\n' "Opening Shadow Translator desktop."
        SHADOW_TRANSLATOR_DOCKER_PROJECT="$project_dir" SHADOW_TRANSLATOR_QWEN_MODEL="$qwen_model" exec "$python" "$project_dir/../shadow_translator/main.py"
        ;;
    logs) compose logs -f ;;
    status) compose ps -a ;;
    stop) compose --profile worker down ;;
    pull-model) compose run --rm ollama-init ;;
esac
