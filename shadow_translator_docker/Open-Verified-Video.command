#!/bin/bash
set -eu
cd "$(dirname "$0")"
export PATH="/usr/local/bin:/opt/homebrew/bin:$HOME/.docker/bin:$PATH"
export SHADOW_OFFLINE_KHMER_TTS=only SHADOW_DUCK_ORIGINAL=1
export SHADOW_TRANSLATOR_DOCKER_PROJECT="$PWD"
cd ../shadow_translator
exec .venv/bin/python - <<'PY'
from pathlib import Path
from PySide6.QtWidgets import QApplication
from app.config import Config, Settings
from app.main_window import MainWindow
from app.srt_utils import load_project
from tempfile import mkdtemp

base = Path("../shadow_translator_docker/output/verified").resolve()
src = Path("../downloads/translator-test/Mr-Dongguo-1955.webm").resolve()
review = base / (src.name + ".shadow.json")
video = base / (src.name + ".hard-km.mp4")
cues = load_project(review, src)
if not video.is_file():
    raise SystemExit("The verified video is missing.")
app = QApplication([])
app.setApplicationName("Shadow Translator")
out = Path(mkdtemp(prefix="review-", dir=base.parent))
cfg = Config(out / "settings.json")
cfg.save(Settings(input_file=str(src), source_language="zh", target_language="km",
                  output_folder=str(out), mirror=False, docker_voiceover=True))
window = MainWindow(cfg)
window.setWindowTitle("Shadow Translator · Verified video")
window.show()
app.processEvents()
key = next(iter(window.jobs))
job = window.jobs[key]
job.exported_video = video
job.pair = ("zh", "km")
job.review = out / review.name
job.review.write_bytes(review.read_bytes())
window.log(f"Loaded {len(cues)} saved subtitles for review. Preview MP4 opens the verified file.")
window.log("New exports use a separate folder. Processing requires Docker services.")
window.table.selectRow(0)
window.raise_()
window.activateWindow()
raise SystemExit(app.exec())
PY
