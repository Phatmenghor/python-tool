"""Background batch scanning and per-file processing."""
from PySide6.QtCore import QThread, Signal

from .config import scan_inputs
from .docker_worker import DOCKER_PROJECT, DockerControl, run_docker
from .media_pipeline import Cancelled, Control, Pipeline


class ScanWorker(QThread):
    scanned = Signal(object, object)
    failed = Signal(str)

    def __init__(self, root, recursive, excluded, parent=None):
        super().__init__(parent)
        self.root, self.recursive, self.excluded = root, recursive, excluded

    def run(self):
        try:
            self.scanned.emit(self.root, scan_inputs(self.root, batch=True, recursive=self.recursive,
                                                     excluded=self.excluded))
        except (OSError, ValueError) as error:
            self.failed.emit(str(error))


class FileWorker(QThread):
    progress = Signal(str, int)
    activity = Signal(str, int, int)
    diagnostic = Signal(str)
    metadata = Signal(object)
    succeeded = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, source, base, settings, edited=None, whisper=None, parent=None):
        super().__init__(parent)
        self.source, self.base, self.settings = source, base, settings
        self.edited, self.whisper = edited, whisper
        self.control = DockerControl() if DOCKER_PROJECT else Control()

    def run(self):
        try:
            if DOCKER_PROJECT:
                run_docker(self)
                return
            pipeline = Pipeline(self.settings, self.control,
                                self.progress.emit, self.diagnostic.emit, self.whisper, self.metadata.emit, self.activity.emit)
            self.succeeded.emit(pipeline.run(self.source, self.base, self.edited))
        except Cancelled:
            self.cancelled.emit()
        except Exception as error:
            if self.control.cancelled:
                self.cancelled.emit()
            else:
                self.failed.emit(str(error))
