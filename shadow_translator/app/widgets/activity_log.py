"""Modeless activity log that stays live while the workspace is in use."""
from collections import deque

from PySide6.QtCore import QTime, Qt
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QDialogButtonBox, QHBoxLayout, QPlainTextEdit,
    QLabel, QProgressBar, QPushButton, QVBoxLayout,
)


from .progress import STEPS, SmoothProgress, cue_progress_text, format_elapsed, job_step_states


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
        layout.addWidget(self.progress)
        self.busy = QProgressBar()
        self.busy.setObjectName("monitorBusy")
        self.busy.setRange(0, 0)
        self.busy.setTextVisible(False)
        self.busy.setFixedHeight(8)
        self.busy.hide()
        layout.addWidget(self.busy)
        layout.addWidget(self.detail)
        layout.addWidget(self.cues)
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
        copy = QPushButton("Copy Log")
        copy.clicked.connect(lambda: QApplication.clipboard().setText("\n".join(line for line, _ in self.entries)))
        toolbar.addWidget(copy)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.close)
        toolbar.addWidget(buttons)
        layout.addLayout(toolbar)

    def show_job(self, job):
        if not self.isVisible():
            return
        state = "Cancelling…" if job.cancelling else "Paused" if job.paused else job.state
        self.file.setText(f"{job.source.name} · {state} · {job.progress}%")
        self.progress.setValue(job.progress)
        for label, name, state in zip(self.steps, STEPS, job_step_states(job)):
            text = f"{name}\n{state}"
            if label.text() != text:
                label.setText(text)
        if job.state in {"Completed", "Failed", "Cancelled"}:
            detail = job.error or job.review_summary or job.state
        else:
            detail = job.detail or job.state
        self.detail.setText(f"{detail} · Elapsed {format_elapsed(job.elapsed)}")
        cues = cue_progress_text(job)
        self.cues.setText(cues)
        self.cues.setVisible(bool(cues))
        self.busy.setVisible(job.waiting and not job.paused and job.state not in {"Completed", "Failed", "Cancelled"})

    def follow_latest(self, enabled):
        if enabled:
            scrollbar = self.output.verticalScrollBar()
            scrollbar.setValue(scrollbar.maximum())

    def refresh_output(self):
        include_review = self.review_details.isChecked()
        self.output.setPlainText("\n".join(line for line, is_review in self.entries if include_review or not is_review))
        self.follow_latest(self.follow.isChecked())

    def append(self, message, *, cue_warning=False):
        line = f"{QTime.currentTime().toString('HH:mm:ss')}  {message}"
        self.entries.append((line, cue_warning))
        if cue_warning and not self.review_details.isChecked():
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
