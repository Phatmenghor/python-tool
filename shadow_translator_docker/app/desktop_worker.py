"""Run one native desktop job inside the Docker worker image."""
from dataclasses import asdict
from datetime import datetime
import json
import os
import re
from pathlib import Path
from threading import Thread

from .config import OLLAMA_ENGINE, VIDEO, Settings, Style
from .media_pipeline import Cancelled, Control, Pipeline
from .srt_utils import Cue
from .translator_engine import installed_models, resolve_model


JOB = ""
STAGE = "Preparing"

LOG_FILE = Path(os.getenv("SHADOW_LOG_FILE", "/desktop/output/shadow-translator.log"))


def _write_log(event, values):
    if event not in {"log", "progress", "activity", "error", "result", "cancelled"}:
        return
    global STAGE
    if event == "progress":
        STAGE = values[0]
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        detail = " | ".join(str(v) for v in values)
        level = ("ERROR" if event == "error" else "WARNING" if re.search(
            "failed|warning|unavailable|silent|review cue|retry", detail, re.I) else
            "DEBUG" if event == "activity" else "INFO")
        with LOG_FILE.open("a", encoding="utf-8") as handle:
            handle.write(f"{stamp} [{level}] [{JOB}] [{STAGE}] [{event}] {detail}\n")
    except OSError:
        pass


def emit(event, *values):
    if event in {"log", "error"}:
        values = tuple(re.sub(r"(?i)(authorization:|password=|api[_-]?key=|token=).*", r"\1[redacted]", str(v)) for v in values)
    _write_log(event, values)
    print(json.dumps([event, *values], ensure_ascii=False), flush=True)


def commands(control, stream):
    for line in stream:
        action = line.decode().strip()
        if action == "cancel":
            control.cancel()
        elif action in {"pause", "resume"}:
            control.pause(action == "pause")
    control.cancel()


def desktop_settings(filename, args, style):
    video = Path(filename).suffix.lower() in VIDEO
    options = {**args, "hard": video, "soft": False, "chinese": False,
               "khmer": not video, "bilingual": False, "dubbing": video and args.get("dubbing", False)}
    return Settings(**options, engine=OLLAMA_ENGINE, style=Style(**style))


def job_paths(request):
    if os.getenv("SHADOW_PORTABLE") == "1":
        source = Path(request["source"]).resolve()
        base = Path(request["output_base"]).resolve()
        if not source.is_relative_to("/desktop/input") or not base.is_relative_to("/desktop/output"):
            raise ValueError("Select a source under /desktop/input and a destination under /desktop/output.")
        return source, base
    return Path("/desktop/input") / request["filename"], Path("/desktop/output") / request["basename"]


def main():
    control = Control()
    try:
        stream = os.fdopen(0, "rb", buffering=0, closefd=False)
        request = json.loads(stream.readline())
        global JOB
        JOB = f"{request.get('job_id', 'worker')} · {request['filename']}"
        settings = desktop_settings(request["filename"], request["settings"], request["style"])
        edited = request["edited"]
        if (edited is None or request.get("repair_flagged")) and settings.source_language != settings.target_language:
            emit("activity", "Checking installed Qwen models", -1, -1)
            settings.llm_model = resolve_model(
                settings.llm_model,
                installed_models(target_language=settings.target_language),
                target_language=settings.target_language,
            )
            emit("log", f"Local Qwen model: {settings.llm_model}")
        Thread(target=commands, args=(control, stream), daemon=True).start()
        worker = Pipeline(settings, control, lambda *values: emit("progress", *values),
                          lambda text: emit("log", text), metadata=lambda info: emit("metadata", asdict(info)),
                          activity=lambda *values: emit("activity", *values))
        source, base = job_paths(request)
        result = worker.run(source, base,
                            [Cue(**cue) for cue in edited] if edited is not None else None,
                            source_identity=request["source"], retranslate=request.get("retranslate", False),
                            repair_flagged=request.get("repair_flagged", False))
        emit("result", [path.name for path in result.files], result.review.name)
    except Cancelled:
        emit("cancelled")
    except Exception as error:
        emit("error", str(error))


if __name__ == "__main__":
    main()
