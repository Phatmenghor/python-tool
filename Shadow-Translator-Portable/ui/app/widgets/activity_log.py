"""Modeless activity log that stays live while the workspace is in use."""
from collections import deque
import re
from pathlib import Path

from PySide6.QtCore import QTime, Qt
from PySide6.QtWidgets import (
    QApplication, QComboBox, QLineEdit, QFileDialog, QCheckBox, QDialog, QDialogButtonBox, QHBoxLayout, QPlainTextEdit,
    QLabel, QProgressBar, QPushButton, QVBoxLayout,
)


from .progress import STEPS, SmoothProgress, cue_progress_text, refresh_stage, job_step_states


class ActivityLog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent, Qt.WindowType.Window)
        self.setWindowTitle("Activity Log · Shadow Translator")
        self.resize(830, 540)
        layout = QVBoxLayout(self)
        self.batch = QLabel("No files started")
        self.file = QLabel("Waiting for a translation")
        self.detail = QLabel()
        self.cues = QLabel()
        for label in (self.batch, self.file, self.detail, self.cues):
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.batch)
        layout.addWidget(self.file)
        steps = QHBoxLayout()
        self.steps = []
        for name in STEPS:
            label = QLabel(f"{name}\nWaiting")
            label.setWordWrap(True)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setObjectName("monitorStep")
            self.steps.append(label)
            steps.addWidget(label, 1)
        layout.addLayout(steps)
        self.progress = SmoothProgress()
        self.progress.setAccessibleName("Current file progress")
        self.progress.setFormat("File · %p%")
        layout.addWidget(self.progress)
        self.stage_progress = SmoothProgress()
        self.stage_progress.setAccessibleName("Current stage progress")
        self.stage_progress.hide()
        layout.addWidget(self.stage_progress)
        self.busy = QProgressBar()
        self.busy.setObjectName("monitorBusy")
        self.busy.setRange(0, 0)
        self.busy.setTextVisible(False)
        self.busy.setFixedHeight(8)
        self.busy.hide()
        layout.addWidget(self.busy)
        layout.addWidget(self.detail)
        layout.addWidget(self.cues)
        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search logs")
        self.video = QComboBox()
        self.video.addItem("All videos")
        self.level = QComboBox()
        self.level.addItems(["All levels", "INFO", "DEBUG", "WARNING", "ERROR"])
        for widget in (self.search, self.video, self.level):
            filters.addWidget(widget)
        layout.addLayout(filters)
        self.search.textChanged.connect(self.refresh_output)
        self.video.currentIndexChanged.connect(self.refresh_output)
        self.level.currentIndexChanged.connect(self.refresh_output)
        self.entries = deque(maxlen=3000)
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setMaximumBlockCount(3000)
        self.output.setAccessibleName("Live activity log")
        layout.addWidget(self.output, 1)
        toolbar = QHBoxLayout()
        self.follow = QCheckBox("Follow latest")
        self.follow.setChecked(True)
        self.follow.toggled.connect(self.follow_latest)
        toolbar.addWidget(self.follow)
        self.review_details = QCheckBox("Show cue warnings")
        self.review_details.toggled.connect(self.refresh_output)
        toolbar.addWidget(self.review_details)
        toolbar.addStretch()
        export = QPushButton("Export")
        export.clicked.connect(self.export_log)
        toolbar.addWidget(export)
        clear = QPushButton("Clear view")
        clear.clicked.connect(self.output.clear)
        toolbar.addWidget(clear)
        copy = QPushButton("Copy Log")
        copy.clicked.connect(lambda: QApplication.clipboard().setText(self.output.toPlainText()))
        toolbar.addWidget(copy)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.close)
        toolbar.addWidget(buttons)
        layout.addLayout(toolbar)

    def show_job(self, job):
        if not self.isVisible():
            return
        state = "Cancelling…" if job.cancelling else "Paused" if job.paused else job.state
        self.file.setText(f"{job.source.name} · {state}")
        running = job.state not in {"Completed", "Cancelled", "Failed", "Ready", "Queued"}
        self.progress.setFormat("Overall calculating…" if running and job.progress == 0 else "File · %p%")
        self.progress.setValue(job.progress)
        refresh_stage(self.stage_progress, job)
        for label, name, state in zip(self.steps, STEPS, job_step_states(job)):
            text = f"{name}\n{state}"
            if label.text() != text:
                label.setText(text)
        if job.state in {"Completed", "Failed", "Cancelled"}:
            detail = job.error or job.review_summary or job.state
        else:
            detail = job.detail or job.state
        self.detail.setText(f"{detail}\n{job.work.timing(job.elapsed)}")
        cues = cue_progress_text(job)
        self.cues.setText(cues)
        self.cues.setVisible(bool(cues))
        self.busy.setVisible(job.waiting and not job.paused and not job.cancelling and job.state not in {"Completed", "Failed", "Cancelled"})

    def follow_latest(self, enabled):
        if enabled:
            scrollbar = self.output.verticalScrollBar()
            scrollbar.setValue(scrollbar.maximum())

    def export_log(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export log", "translator.log")
        if path:
            Path(path).write_text(self.output.toPlainText(), encoding="utf-8")

    def matches(self, line):
        return (self.search.text().casefold() in line.casefold()
                and (not self.video.currentIndex() or self.video.currentText() in line)
                and (not self.level.currentIndex() or f"[{self.level.currentText()}]" in line))

    def refresh_output(self):
        include_review = self.review_details.isChecked()
        self.output.setPlainText("\n".join(line for line, is_review in self.entries if (include_review or not is_review) and self.matches(line)))
        self.follow_latest(self.follow.isChecked())

    def append(self, message, *, cue_warning=False, job_key=None, stage=None):
        message = re.sub(r"(?i)(authorization:|password=|api[_-]?key=|token=).*", r"\1[redacted]", message)
        parent = self.parent()
        key = job_key if job_key is not None else getattr(parent, "current_id", None)
        job = parent.jobs.get(key) if key is not None else None
        context = ""
        if job:
            name = job.source.name
            if self.video.findText(name) < 0:
                self.video.addItem(name)
            context = f"#{key+1} {stage or job.state} · " + ("" if name in message else name + " · ")
        level = ("ERROR" if re.search("failed|error|timed out", message, re.I) else
                 "WARNING" if cue_warning or re.search("silent|warning|retry|unavailable", message, re.I) else
                 "DEBUG" if message.startswith(("frame=", "[", "  ")) else "INFO")
        line = f"{QTime.currentTime().toString('HH:mm:ss')} [{level}] {context}{message}"
        self.entries.append((line, cue_warning))
        if not self.matches(line) or (cue_warning and not self.review_details.isChecked()):
            return
        scrollbar = self.output.verticalScrollBar()
        position = scrollbar.value()
        self.output.appendPlainText(line)
        if self.follow.isChecked():
            self.follow_latest(True)
        else:
            scrollbar.setValue(position)

    def open_window(self):
        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        self.raise_()
        self.activateWindow()
