"""Connect the native desktop worker signals to a one-shot Compose job."""
from dataclasses import asdict
import json
import os
from pathlib import Path
import subprocess
from threading import Lock

from .media_pipeline import MediaInfo, Result
from .srt_utils import Cue, validate_cue


DOCKER_PROJECT = os.getenv("SHADOW_TRANSLATOR_DOCKER_PROJECT")


def docker_model_label(configured=""):
    if model := configured.strip():
        return f"Qwen · {model}"
    if model := os.getenv("SHADOW_TRANSLATOR_QWEN_MODEL", "").strip():
        return f"Qwen Auto · {model}"
    return "Qwen Auto"



def reviewed_override(project, source, pair, current_review=None):
    """Match an approved subtitle project to the exact media and target."""
    source = source.resolve()
    try:
        info = source.stat()
        current_mtime = current_review.stat().st_mtime_ns if current_review and current_review.is_file() else -1
    except OSError:
        return None
    for path in sorted((Path(project) / "output").glob("*.reviewed.*.shadow.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            origin, target = data["pair"]
            if (data["source"] != str(source) or data["source_fingerprint"] != [info.st_size, info.st_mtime_ns]
                    or target != pair[1] or origin not in {pair[0], "auto"}):
                continue
            if path.stat().st_mtime_ns < current_mtime:
                from .srt_utils import load_project

                return (origin, target), load_project(current_review, source)
            cues = [validate_cue(Cue(**cue)) for cue in data["cues"]]
            if cues:
                return (origin, target), cues
        except (OSError, TypeError, ValueError, KeyError):
            continue
    return None

class DockerControl:
    def __init__(self):
        self.process = None
        self.cancelled = False
        self.paused = False
        self.lock = Lock()

    def send(self, message):
        if self.process is not None:
            try:
                self.process.stdin.write(message + "\n")
                self.process.stdin.flush()
            except (BrokenPipeError, OSError, ValueError):
                pass

    def pause(self, state):
        with self.lock:
            self.paused = state
            self.send("pause" if state else "resume")

    def cancel(self):
        with self.lock:
            self.cancelled = True
            self.send("cancel")


def run_docker(worker):
    worker.progress.emit("Preparing Docker", 0)
    worker.activity.emit("Starting the Docker worker", -1, -1)
    source, base = worker.source.resolve(), worker.base.resolve()
    base.parent.mkdir(parents=True, exist_ok=True)
    data = asdict(worker.settings)
    fields = ("source_language", "target_language", "variant", "model", "llm_model",
              "hard", "soft", "chinese", "khmer", "bilingual", "dubbing", "voice")
    request = dict(job_id=vars(worker).get("job_id", "worker"), source=str(source), filename=source.name, basename=base.name,
                   settings={field: data[field] for field in fields}, style=data["style"],
                   retranslate=getattr(worker, "retranslate", False) is True,
                   repair_flagged=getattr(worker, "repair_flagged", False) is True,
                   edited=None if worker.edited is None else [asdict(cue) for cue in worker.edited])
    if os.getenv("SHADOW_PORTABLE") == "1":
        # The worker shares our container. Never mount the Docker daemon socket.
        import sys
        command = [sys.executable, "-m", "app.desktop_worker"]
        request["output_base"] = str(base)
    else:
        command = ["docker", "compose"]
        tts_override = Path(DOCKER_PROJECT) / "docker-compose.tts.yml"
        if tts_override.is_file():
            command += ["-f", "docker-compose.yml", "-f", "docker-compose.tts.yml"]
        command += ["run", "--rm", "--no-deps", "-T",
                   "-v", f"{source.parent}:/desktop/input:ro", "-v", f"{base.parent}:/desktop/output",
                   "app", "python", "-m", "app.desktop_worker"]
    control = worker.control
    terminal = None
    diagnostics = []
    with subprocess.Popen(command, cwd=Path(DOCKER_PROJECT), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace") as process:
        with control.lock:
            control.process = process
            control.send(json.dumps(request, ensure_ascii=False))
            if control.cancelled:
                control.send("cancel")
            elif control.paused:
                control.send("pause")
        try:
            for line in process.stdout:
                try:
                    event, *values = json.loads(line)
                except (ValueError, TypeError):
                    diagnostics.append(line.strip())
                    worker.diagnostic.emit(line.strip())
                    continue
                if event == "progress":
                    worker.progress.emit(*values)
                elif event == "activity":
                    worker.activity.emit(*values)
                elif event == "metadata":
                    worker.metadata.emit(MediaInfo(**values[0]))
                elif event == "log":
                    worker.diagnostic.emit(*values)
                elif event in {"result", "error", "cancelled"}:
                    terminal = event, values
        finally:
            with control.lock:
                control.process = None
    if control.cancelled or (terminal and terminal[0] == "cancelled"):
        worker.cancelled.emit()
    elif terminal and terminal[0] == "result" and process.returncode == 0:
        files, review = terminal[1]
        worker.succeeded.emit(Result(tuple(base.parent / name for name in files), base.parent / review))
    else:
        message = terminal[1][0] if terminal and terminal[0] == "error" else "\n".join(diagnostics[-4:])
        if process.returncode == 137:
            message = "Worker was killed. Check Docker memory, close unused models and retry from the checkpoint."
        elif "cannot connect to the docker daemon" in message.lower():
            message = "Docker disconnected. Start Docker Desktop, wait until ready and retry."
        worker.failed.emit(message or f"Docker worker exited with status {process.returncode}. Check Docker logs and retry.")
