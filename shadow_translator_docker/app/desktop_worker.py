"""Run one native desktop job inside the Docker worker image."""
from dataclasses import asdict
from datetime import datetime
import json
import os
from pathlib import Path
from threading import Thread

from .config import OLLAMA_ENGINE, VIDEO, Settings, Style
from .media_pipeline import Cancelled, Control, Pipeline
from .srt_utils import Cue
from .translator_engine import installed_models, resolve_model


LOG_FILE = Path(os.getenv("SHADOW_LOG_FILE", "/desktop/output/shadow-translator.log"))


def _write_log(event, values):
    if event not in {"log", "progress", "activity", "error", "result", "cancelled"}:
        return
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        detail = " | ".join(str(v) for v in values)
        with LOG_FILE.open("a", encoding="utf-8") as handle:
            handle.write(f"{stamp}  [{event}] {detail}\n")
    except OSError:
        pass


def emit(event, *values):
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


def main():
    control = Control()
    try:
        stream = os.fdopen(0, "rb", buffering=0, closefd=False)
        request = json.loads(stream.readline())
        settings = desktop_settings(request["filename"], request["settings"], request["style"])
        edited = request["edited"]
        if edited is None and settings.source_language != settings.target_language:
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
        result = worker.run(Path("/desktop/input") / request["filename"],
                            Path("/desktop/output") / request["basename"],
                            [Cue(**cue) for cue in edited] if edited is not None else None,
                            source_identity=request["source"], retranslate=request.get("retranslate", False))
        emit("result", [path.name for path in result.files], result.review.name)
    except Cancelled:
        emit("cancelled")
    except Exception as error:
        emit("error", str(error))


if __name__ == "__main__":
    main()
