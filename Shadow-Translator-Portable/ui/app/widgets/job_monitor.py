"""A separate live monitor for one translation job."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QTableWidget, QTableWidgetItem, QHeaderView, QDialog, QDialogButtonBox, QLabel, QPlainTextEdit, QProgressBar, QVBoxLayout

from ..languages import language_name
from .progress import TIMELINE, phase, format_elapsed, STEPS, SmoothProgress, cue_progress_text, refresh_stage, job_step_states, step_index


class JobMonitor(QDialog):
    def __init__(self, job, parent, *, retry, settings, pause, cancel, remove):
        super().__init__(parent, Qt.WindowType.Window)
        self.job = job
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("File Monitor · Shadow Translator")
        self.resize(900, 780)
        layout = QVBoxLayout(self)
        self.file = self.text_label()
        self.file.setText(str(job.source))
        layout.addWidget(self.file)
        self.state = self.text_label()
        layout.addWidget(self.state)
        self.steps = []
        for number, name in enumerate(STEPS, 1):
            label = self.text_label()
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setObjectName("monitorStep")
            label.hide()
            self.steps.append((number, name, label))
        self.timeline = QTableWidget(len(TIMELINE), 7)
        self.timeline.setHorizontalHeaderLabels(["Operation", "State", "Units", "Progress", "Started", "Duration", "Remaining"])
        self.timeline.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.timeline.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.timeline.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.timeline.horizontalHeader().setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        self.timeline.verticalHeader().hide()
        self.timeline.verticalHeader().setDefaultSectionSize(25)
        self.timeline.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.timeline.setMinimumHeight(230)
        layout.addWidget(self.timeline, 4)
        self.metrics = self.text_label()
        layout.addWidget(self.metrics)
        self.progress = SmoothProgress()
        self.progress.setRange(0, 100)
        self.progress.setFormat("File · %p%")
        layout.addWidget(self.progress)
        self.stage_progress = SmoothProgress()
        self.stage_progress.setAccessibleName("Current stage progress")
        self.stage_progress.hide()
        layout.addWidget(self.stage_progress)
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
        active = phase(job.state)
        self.metrics.setText(" · ".join(f"{key} {value}" for key, value in job.live.items()))
        for row, title in enumerate(TIMELINE):
            entry = job.timeline.get(row, {})
            status = entry.get("status", "Skipped" if active is not None and row < active else "Pending")
            if status == "Running" and job.paused:
                status = "Paused"
            span = entry.get("duration", job.elapsed - entry.get("start", job.elapsed))
            estimate = ""
            if status == "Running":
                eta = job.work.eta(job.elapsed)
                estimate = format_elapsed(eta) if eta else "Calculating..."
            ratio = entry.get("fraction")
            values = (title, status, str(entry.get("units", "")), f"{ratio:.1%}" if ratio is not None else "",
                      entry.get("time", ""), format_elapsed(span) if "start" in entry else "", estimate)
            for col, value in enumerate(values):
                cell = self.timeline.item(row, col)
                if cell is None:
                    cell = QTableWidgetItem()
                    self.timeline.setItem(row, col, cell)
                if cell.text() != value:
                    cell.setText(value)
                    cell.setToolTip(value)
                    if col == 1:
                        cell.setForeground(QColor({"Completed": "#72d8a4", "Cached": "#72d8a4",
                                                   "Running": "#d9caff", "Failed": "#ff9ead",
                                                   "Paused": "#eac483"}.get(value, "#aab6c9")))
        running = job.state not in {"Completed", "Cancelled", "Failed", "Ready", "Queued"}
        self.progress.setFormat("Overall calculating…" if running and job.progress == 0 else "File · %p%")
        self.progress.setValue(job.progress)
        refresh_stage(self.stage_progress, job)
        for (number, name, label), state in zip(self.steps, job_step_states(job)):
            text = f"{number}. {name}\n{state}"
            if label.text() != text:
                label.setText(text)
                color = {"Done": "#72d8a4", "In progress": "#d9caff", "Failed": "#ff9ead",
                         "Paused": "#eac483", "Cancelled": "#aab6c9"}.get(state, "#aab6c9")
                label.setStyleSheet(f"color: {color};")
        detail = job.detail if job.state not in {"Completed", "Failed", "Cancelled"} else job.review_summary or job.state
        self.detail.setText(f"{'Paused · ' if job.paused else ''}{detail or job.state}\n{job.work.timing(job.elapsed)}")
        cues = cue_progress_text(job)
        self.cues.setText(cues)
        self.cues.setVisible(bool(cues))
        self.busy.setVisible(job.waiting and not job.paused and not job.cancelling and step_index(job.state) is not None)
        self.output.setText(f"Output: {job.base.parent}" if job.base else "Output will appear when the file is queued.")
        log = "\n".join(job.notes)
        if self.log.toPlainText() != log:
            bar = self.log.verticalScrollBar()
            at_bottom = bar.value() == bar.maximum()
            position = bar.value()
            self.log.setPlainText(log)
            bar.setValue(bar.maximum() if at_bottom else position)
