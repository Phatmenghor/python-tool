"""Image-only integration check using synthetic subtitles and no model network."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtWidgets import QApplication

from app.config import Config
from app.fonts import register_fonts
from app.main_window import MainWindow
from app.srt_utils import Cue
from app.workers import FileWorker


def check():
    qt = QApplication([])
    register_fonts(os.environ["SHADOW_TRANSLATOR_DOCKER_PROJECT"])
    with TemporaryDirectory(dir="/desktop/input") as inputs, TemporaryDirectory(dir="/desktop/output") as outputs:
        window = MainWindow(Config(Path(outputs) / "test.json"))
        window.show()
        qt.processEvents()
        assert window.output_path.text() == "/desktop/output"
        assert window.input_start() == "/desktop/input"
        source = Path(inputs) / "ភ្នំពេញ.srt"
        source.write_text("1\n00:00:00,000 --> 00:00:02,000\nHello\n", encoding="utf-8")
        settings = window.settings
        settings.source_language, settings.target_language = "en", "km"
        worker = FileWorker(source, Path(outputs) / "subfolder" / source.name,
                            settings, edited=[Cue(0, 2000, "Hello", "សួស្តី")])
        failures, results = [], []
        worker.failed.connect(failures.append)
        worker.succeeded.connect(results.append)
        worker.run()
        assert results and not failures, failures
        assert "សួស្តី" in results[0].files[0].read_text(encoding="utf-8")
        print("Desktop and portable worker passed the Khmer subtitle round trip")


if __name__ == "__main__":
    check()
