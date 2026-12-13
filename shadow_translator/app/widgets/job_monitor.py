"""A separate live monitor for one translation job."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QPlainTextEdit, QProgressBar, QVBoxLayout

from ..languages import language_name
from .progress import STEPS, SmoothProgress, format_elapsed, step_index


class JobMonitor(QDialog):
    def __init__(self, job, parent, *, retry, settings):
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

    def refresh(self):
        job = self.job
        recoverable = job.state in {"Failed", "Cancelled"}
        self.retry.setVisible(recoverable)
        self.settings.setVisible(recoverable)
        pair = " → ".join(language_name(code) for code in job.pair) if job.pair else ""
        self.state.setText(" · ".join(value for value in (job.state, pair, job.error) if value))
        self.progress.setValue(job.progress)
        active = step_index(job.state)
        if job.state in {"Failed", "Cancelled"}:
            active = job.last_step
        for index, (number, name, label) in enumerate(self.steps):
            if index == active:
                state = job.state if job.state in {"Failed", "Cancelled"} else "Paused" if job.paused else "In progress"
            elif index in job.steps:
                state = "Done"
            elif (active is not None and index < active) or job.state == "Completed":
                state = "Skipped"
            else:
                state = "Waiting"
            text = f"{number}. {name}\n{state}"
            if label.text() != text:
                label.setText(text)
                color = {"Done": "#72d8a4", "In progress": "#d9caff", "Failed": "#ff9ead",
                         "Paused": "#eac483", "Cancelled": "#aab6c9"}.get(state, "#aab6c9")
                label.setStyleSheet(f"color: {color};")
        detail = job.detail if job.state not in {"Completed", "Failed", "Cancelled"} else job.state
        self.detail.setText(f"{'Paused · ' if job.paused else ''}{detail or job.state} · Elapsed {format_elapsed(job.elapsed)}")
        self.busy.setVisible(job.waiting and not job.paused and step_index(job.state) is not None)
        self.output.setText(f"Output: {job.base.parent}" if job.base else "Output will appear when the file is queued.")
        log = "\n".join(job.notes)
        if self.log.toPlainText() != log:
            bar = self.log.verticalScrollBar()
            at_bottom = bar.value() == bar.maximum()
            position = bar.value()
            self.log.setPlainText(log)
            bar.setValue(bar.maximum() if at_bottom else position)
