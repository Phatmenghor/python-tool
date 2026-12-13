"""A separate live monitor for one translation job."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QPlainTextEdit, QProgressBar, QVBoxLayout

from ..languages import language_name
from .progress import STEPS, SmoothProgress, cue_progress_text, format_elapsed, job_step_states, step_index


class JobMonitor(QDialog):
    def __init__(self, job, parent, *, retry, settings, pause, cancel, remove):
        super().__init__(parent, Qt.WindowType.Window)
        self.job = job
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("File Monitor · Shadow Translator")
        self.resize(730, 470)
        layout = QVBoxLayout(self)
        self.file = self.text_label()
        self.file.setText(str(job.source))
        layout.addWidget(self.file)
        self.state = self.text_label()
        layout.addWidget(self.state)
        step_row = QHBoxLayout()
        self.steps = []
        for number, name in enumerate(STEPS, 1):
            label = self.text_label()
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setObjectName("monitorStep")
            step_row.addWidget(label, 1)
            self.steps.append((number, name, label))
        layout.addLayout(step_row)
        self.progress = SmoothProgress()
        self.progress.setRange(0, 100)
        layout.addWidget(self.progress)
        self.detail = self.text_label()
        layout.addWidget(self.detail)
        self.cues = self.text_label()
        layout.addWidget(self.cues)
        self.busy = QProgressBar()
        self.busy.setObjectName("monitorBusy")
        self.busy.setRange(0, 0)
        self.busy.setTextVisible(False)
        self.busy.setFixedHeight(9)
        layout.addWidget(self.busy)
        self.output = self.text_label()
        layout.addWidget(self.output)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setAccessibleName("File activity")
        layout.addWidget(self.log, 1)
        controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.retry = controls.addButton("Retry", QDialogButtonBox.ButtonRole.ActionRole)
        self.settings = controls.addButton("Settings…", QDialogButtonBox.ButtonRole.ActionRole)
        self.pause = controls.addButton("Pause", QDialogButtonBox.ButtonRole.ActionRole)
        self.cancel = controls.addButton("Cancel File", QDialogButtonBox.ButtonRole.ActionRole)
        self.remove = controls.addButton("Remove", QDialogButtonBox.ButtonRole.ActionRole)
        self.pause.clicked.connect(pause)
        self.cancel.clicked.connect(cancel)
        self.remove.clicked.connect(remove)
        self.retry.clicked.connect(retry)
        self.settings.clicked.connect(settings)
        controls.rejected.connect(self.close)
        layout.addWidget(controls)
        self.refresh()

    @staticmethod
    def text_label():
        label = QLabel()
        label.setWordWrap(True)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        return label

    def set_job_controls(self, can_pause, can_cancel, can_remove):
        self.pause.setVisible(can_pause)
        self.cancel.setVisible(can_cancel)
        self.remove.setVisible(can_remove)

    def refresh(self):
        job = self.job
        self.pause.setText("Resume" if job.paused else "Pause")
        recoverable = job.state in {"Failed", "Cancelled"}
        self.retry.setVisible(recoverable)
        self.settings.setVisible(recoverable)
        pair = " → ".join(language_name(code) for code in job.pair) if job.pair else ""
        self.state.setText(" · ".join(value for value in ("Cancelling…" if job.cancelling else job.state, pair, job.error) if value))
        self.progress.setValue(job.progress)
        for (number, name, label), state in zip(self.steps, job_step_states(job)):
            text = f"{number}. {name}\n{state}"
            if label.text() != text:
                label.setText(text)
                color = {"Done": "#72d8a4", "In progress": "#d9caff", "Failed": "#ff9ead",
                         "Paused": "#eac483", "Cancelled": "#aab6c9"}.get(state, "#aab6c9")
                label.setStyleSheet(f"color: {color};")
        detail = job.detail if job.state not in {"Completed", "Failed", "Cancelled"} else job.review_summary or job.state
        self.detail.setText(f"{'Paused · ' if job.paused else ''}{detail or job.state} · Elapsed {format_elapsed(job.elapsed)}")
        cues = cue_progress_text(job)
        self.cues.setText(cues)
        self.cues.setVisible(bool(cues))
        self.busy.setVisible(job.waiting and not job.paused and step_index(job.state) is not None)
        self.output.setText(f"Output: {job.base.parent}" if job.base else "Output will appear when the file is queued.")
        log = "\n".join(job.notes)
        if self.log.toPlainText() != log:
            bar = self.log.verticalScrollBar()
            at_bottom = bar.value() == bar.maximum()
            position = bar.value()
            self.log.setPlainText(log)
            bar.setValue(bar.maximum() if at_bottom else position)
