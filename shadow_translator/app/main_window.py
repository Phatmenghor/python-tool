"""Single-file and folder workflows, queue controls, and subtitle review."""
from collections import deque
from dataclasses import dataclass, replace
from pathlib import Path
import json
import os
import shutil
import subprocess
import sys
import time

from PySide6.QtCore import QByteArray, QTimer, Qt
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QFileDialog, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar, QStackedWidget,
    QTabWidget, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget,
)

from .config import Config, OUTPUT_FOLDER, SUPPORTED, VARIANTS, output_base, scan_inputs
from .media_pipeline import Whisper
from .srt_utils import load_project, project_path, save_project
from .theme import QSS, STAGE_COLORS, button, muted
from .widgets.settings_dialog import SettingsDialog, combo
from .widgets.subtitle_editor import SubtitleEditor
from .workers import FileWorker, ScanWorker

ROLE = Qt.ItemDataRole.UserRole
TERMINAL = {"Completed", "Failed", "Cancelled"}
INPUT_FILTER = "Supported files (" + " ".join("*" + extension for extension in sorted(SUPPORTED)) + ");;All files (*)"


@dataclass
class Job:
    source: Path
    root: Path
    size: int
    state: str = "Ready"
    progress: int = 0
    duration: float = 0
    base: Path | None = None
    review: Path | None = None
    error: str = ""
    edits: list | None = None


class MainWindow(QMainWindow):
    def __init__(self, config=None):
        super().__init__()
        self.config = config or Config()
        self.settings = self.config.load()
        self.api_key = ""
        self.jobs = {}
        self.next_id = 0
        self.pending = deque()
        self.batch = {}
        self.worker = None
        self.scanner = None
        self.current_id = None
        self.started = 0.0
        self.paused = False
        self.closing = False
        self.whisper = Whisper()
        self.setWindowTitle("Shadow Translator (Chinese → Khmer)")
        self.resize(1310, 820)
        self.setMinimumSize(1040, 600)
        self.setStyleSheet(QSS)
        self.build()
        if self.settings.geometry:
            self.restoreGeometry(QByteArray.fromBase64(self.settings.geometry.encode("ascii", "ignore")))
        self.update_footer()
        QTimer.singleShot(0, self.restore_input)

    def build(self):
        base = QWidget()
        outer = QVBoxLayout(base)
        outer.setContentsMargins(18, 12, 18, 14)
        headline = QHBoxLayout()
        name = QLabel("Shadow Translator")
        name.setObjectName("brand")
        headline.addWidget(name)
        headline.addWidget(muted("Chinese → Khmer  ·  ភាសាខ្មែរ"))
        headline.addStretch()
        headline.addWidget(muted("FFmpeg ready" if shutil.which("ffmpeg") and shutil.which("ffprobe") else "FFmpeg unavailable"))
        self.settings_button = button("Settings & Subtitle Style", self.edit_settings)
        headline.addWidget(self.settings_button)
        outer.addLayout(headline)
        self.tabs = QTabWidget()
        batch_page = QWidget()
        page = QVBoxLayout(batch_page)
        page.addWidget(self.input_panel())
        page.addWidget(self.options_panel())
        toolbar = QHBoxLayout()
        self.add_files_button = button("Add Files", lambda: self.pick_files(multiple=True))
        self.add_folder_button = button("Add Folder", self.pick_folder)
        for control in (self.add_files_button, self.add_folder_button, button("Remove Selected", self.remove_selected),
                        button("Clear Completed", lambda: self.remove_keys(k for k, j in self.jobs.items() if j.state == "Completed")),
                        button("Clear All", lambda: self.remove_keys(tuple(self.jobs)))):
            toolbar.addWidget(control)
        toolbar.addStretch()
        self.queue_count = muted()
        toolbar.addWidget(self.queue_count)
        page.addLayout(toolbar)
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["☑", "#", "File Name", "Duration / Size",
                                             "Current Stage", "Progress / ETA", "Actions"])
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(38)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(5, 160)
        header.sectionClicked.connect(self.header_clicked)
        for key in ("Delete", "Backspace"):
            shortcut = QShortcut(QKeySequence(key), self.table)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(self.remove_selected)
        page.addWidget(self.table, 1)
        self.tabs.addTab(batch_page, "Translation Queue")
        self.editor = SubtitleEditor()
        self.editor.save_requested.connect(self.save_edits)
        self.tabs.addTab(self.editor, "Subtitle Review")
        outer.addWidget(self.tabs, 1)
        actions = QHBoxLayout()
        self.start_button = button("Start Translation", self.start, True)
        self.pause_button = button("Pause", self.toggle_pause)
        self.cancel_button = button("Cancel All", self.cancel_all)
        for control in (self.start_button, self.pause_button, self.cancel_button,
                        button("Retry Failed", lambda: self.start(failed_only=True))):
            actions.addWidget(control)
        actions.addStretch()
        self.stage = muted("Ready")
        actions.addWidget(self.stage)
        outer.addLayout(actions)
        self.activity = QPlainTextEdit()
        self.activity.setMaximumBlockCount(1200)
        self.activity.setReadOnly(True)
        self.activity.setMaximumHeight(150)
        self.activity.hide()
        outer.addWidget(self.activity)
        footer = QHBoxLayout()
        footer.addWidget(button("Activity Log", lambda: self.activity.setVisible(self.activity.isHidden())))
        self.summary = muted()
        footer.addWidget(self.summary)
        self.overall = QProgressBar()
        footer.addWidget(self.overall, 1)
        self.last_log = muted()
        self.last_log.setMaximumWidth(300)
        footer.addWidget(self.last_log)
        outer.addLayout(footer)
        self.setCentralWidget(base)

    def input_panel(self):
        panel = QGroupBox("Input & output")
        layout = QGridLayout(panel)
        self.mode = combo(["Single File", "Full Folder / Batch"], "Full Folder / Batch" if self.settings.batch else "Single File")
        self.mode.setAccessibleName("Input mode")
        self.mode.currentIndexChanged.connect(self.switch_mode)
        self.input_stack = QStackedWidget()
        for value, label, handler in (
            (self.settings.input_file, "Choose File…", self.pick_files),
            (self.settings.input_folder, "Choose Folder…", self.pick_folder),
        ):
            page = QWidget()
            row = QHBoxLayout(page)
            row.setContentsMargins(0, 0, 0, 0)
            field = QLineEdit(value)
            field.setReadOnly(True)
            field.setPlaceholderText(label.rstrip("…"))
            row.addWidget(field, 1)
            row.addWidget(button(label, handler))
            self.input_stack.addWidget(page)
        self.file_path = self.input_stack.widget(0).findChild(QLineEdit)
        self.folder_path = self.input_stack.widget(1).findChild(QLineEdit)
        self.recursive = QCheckBox("Include Subfolders")
        self.recursive.setChecked(self.settings.recursive)
        self.mirror = QCheckBox("Auto-Mirror Input Folder Structure")
        self.mirror.setChecked(self.settings.mirror)
        self.output_path = QLineEdit(self.settings.output_folder)
        self.output_path.setReadOnly(True)
        self.output_path.setPlaceholderText("Default: translated_khmer inside the input folder")
        layout.addWidget(self.mode, 0, 0)
        layout.addWidget(self.input_stack, 0, 1, 1, 3)
        layout.addWidget(button("Open Input Folder", self.open_input), 0, 4)
        layout.addWidget(self.recursive, 1, 0, 1, 2)
        layout.addWidget(self.mirror, 1, 2, 1, 2)
        layout.addWidget(QLabel("Output folder"), 2, 0)
        layout.addWidget(self.output_path, 2, 1, 1, 2)
        folder_controls = QHBoxLayout()
        folder_controls.addWidget(button("Choose…", self.choose_output))
        folder_controls.addWidget(button("Use Default", self.output_path.clear))
        layout.addLayout(folder_controls, 2, 3)
        layout.addWidget(button("Open Output Folder", self.open_output_root), 2, 4)
        layout.setColumnStretch(1, 1)
        self.switch_mode(self.mode.currentIndex())
        return panel

    def options_panel(self):
        panel = QGroupBox("Translation & exports")
        layout = QGridLayout(panel)
        self.variant = combo(VARIANTS, self.settings.variant)
        self.variant.setItemText(0, "Auto-Detect Chinese (Simplified & Traditional)")
        self.variant.setItemText(1, "Simplified Chinese (简体中文)")
        self.variant.setItemText(2, "Traditional Chinese (繁體中文)")
        self.model_summary = muted(f"Whisper {self.settings.model}  ·  {self.settings.engine}")
        layout.addWidget(QLabel("Chinese variant"), 0, 0)
        layout.addWidget(self.variant, 0, 1, 1, 2)
        layout.addWidget(self.model_summary, 0, 3)
        self.output_options = {}
        options = [
            ("hard", "Khmer Hard-Sub MP4"), ("khmer", "Khmer .km.srt"), ("bilingual", "Bilingual .zh-km.srt"),
            ("soft", "Khmer Soft-Sub MP4"), ("chinese", "Chinese .zh.srt"), ("dubbing", "Khmer AI Voice Dubbing"),
        ]
        for index, (key, title) in enumerate(options):
            checkbox = QCheckBox(title)
            checkbox.setChecked(getattr(self.settings, key))
            self.output_options[key] = checkbox
            layout.addWidget(checkbox, 1 + index // 3, index % 3)
        return panel

    def switch_mode(self, index):
        self.input_stack.setCurrentIndex(index)
        self.recursive.setEnabled(index == 1)

    def edit_settings(self):
        self.sync_settings()
        dialog = SettingsDialog(self.settings, self.api_key, self)
        if dialog.exec():
            self.settings, self.api_key = dialog.settings, dialog.api_key
            self.model_summary.setText(f"Whisper {self.settings.model}  ·  {self.settings.engine}")
            self.persist()

    def sync_settings(self):
        self.settings.batch = self.mode.currentIndex() == 1
        self.settings.input_file = self.file_path.text()
        self.settings.input_folder = self.folder_path.text()
        self.settings.output_folder = self.output_path.text()
        self.settings.recursive = self.recursive.isChecked()
        self.settings.mirror = self.mirror.isChecked()
        self.settings.variant = VARIANTS[self.variant.currentIndex()]
        self.settings.geometry = bytes(self.saveGeometry().toBase64()).decode("ascii")
        for name, control in self.output_options.items():
            setattr(self.settings, name, control.isChecked())

    def persist(self):
        self.sync_settings()
        try:
            self.config.save(self.settings)
        except OSError as error:
            self.log(f"Could not save settings: {error}")

    def restore_input(self):
        if self.closing or self.jobs or self.scanner:
            return
        if self.settings.batch and self.settings.input_folder:
            root = Path(self.settings.input_folder).expanduser()
            if root.is_dir():
                self.scan_folder(root)
        elif self.settings.input_file:
            try:
                source, = scan_inputs(self.settings.input_file)
                self.add_sources(source.parent, [source])
            except (ValueError, OSError) as error:
                self.log(str(error))

    def pick_files(self, multiple=False):
        if multiple:
            names, _ = QFileDialog.getOpenFileNames(self, "Add supported files", self.input_start(), INPUT_FILTER)
        else:
            name, _ = QFileDialog.getOpenFileName(self, "Choose a file", self.input_start(), INPUT_FILTER)
            names = [name] if name else []
        if names:
            self.mode.setCurrentIndex(0)
            self.file_path.setText(names[-1])
            for name in names:
                try:
                    source, = scan_inputs(name)
                    self.add_sources(source.parent, [source])
                except (ValueError, OSError) as error:
                    self.log(str(error))
            self.persist()

    def pick_folder(self):
        path = QFileDialog.getExistingDirectory(self, "Choose an input folder", self.input_start())
        if path:
            self.mode.setCurrentIndex(1)
            self.folder_path.setText(path)
            self.scan_folder(Path(path))
            self.persist()

    def scan_folder(self, root):
        if self.scanner is not None:
            self.log("A folder scan is already running.")
            return
        self.scanner = ScanWorker(root.expanduser().resolve(), self.recursive.isChecked(),
                                  self.output_path.text() or None, self)
        self.scanner.scanned.connect(self.add_sources)
        self.scanner.failed.connect(self.log)
        self.scanner.finished.connect(self.scan_finished)
        self.scanner.start()
        self.update_footer()

    def scan_finished(self):
        self.scanner.deleteLater()
        self.scanner = None
        self.update_footer()
        self.finish_close()

    def input_start(self):
        if self.mode.currentIndex() == 1 and self.folder_path.text():
            return self.folder_path.text()
        if self.file_path.text():
            return str(Path(self.file_path.text()).parent)
        return str(Path.home())

    def choose_output(self):
        path = QFileDialog.getExistingDirectory(self, "Choose an output folder", self.output_path.text() or self.input_start())
        if path:
            self.output_path.setText(path)
            self.persist()

    def open_directory(self, path, create=False):
        try:
            path = Path(path).expanduser().resolve()
            if create:
                path.mkdir(parents=True, exist_ok=True)
            if not path.is_dir():
                raise ValueError("The folder does not exist.")
            if sys.platform == "win32":
                os.startfile(str(path))
            else:
                subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)])
        except (ValueError, OSError) as error:
            self.log(str(error))

    def open_input(self):
        self.open_directory(self.input_start())

    def open_output_root(self):
        self.open_directory(self.output_path.text() or (Path(self.input_start()) / OUTPUT_FOLDER), create=True)

    def add_sources(self, root, sources):
        known = {job.source for job in self.jobs.values()}
        for source in sources:
            source = Path(source).resolve()
            if source in known:
                continue
            try:
                size = source.stat().st_size
            except OSError as error:
                self.log(str(error))
                continue
            key = self.next_id
            self.next_id += 1
            self.jobs[key] = Job(source, Path(root).resolve(), size)
            known.add(source)
            self.add_row(key)
        if not sources:
            self.log("No supported media or subtitle files were found.")
        self.update_footer()

    def add_row(self, key):
        job = self.jobs[key]
        row = self.table.rowCount()
        self.table.insertRow(row)
        selected = QTableWidgetItem()
        selected.setData(ROLE, key)
        selected.setFlags(selected.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        selected.setCheckState(Qt.CheckState.Checked)
        self.table.setItem(row, 0, selected)
        for column, value in ((1, str(row + 1)), (2, job.source.name), (3, ""), (4, job.state)):
            item = QTableWidgetItem(value)
            self.table.setItem(row, column, item)
        self.table.item(row, 2).setToolTip(str(job.source))
        self.table.setCellWidget(row, 5, QProgressBar())
        actions = QWidget()
        row_layout = QHBoxLayout(actions)
        row_layout.setContentsMargins(3, 0, 3, 0)
        row_layout.setSpacing(2)
        for label, name, callback in (
            ("Review", "Preview / Edit Subtitles", lambda: self.open_review(key)),
            ("✕", "Remove", lambda: self.remove_keys([key])),
            ("Output", "Open Output", lambda: self.open_job_output(key)),
            ("Retry", "Retry", lambda: self.start(keys=[key], failed_only=True)),
        ):
            tool = QToolButton()
            tool.setText(label)
            tool.setToolTip(name)
            tool.setAccessibleName(name)
            tool.clicked.connect(lambda _checked, run=callback: run())
            row_layout.addWidget(tool)
        self.table.setCellWidget(row, 6, actions)
        self.update_row(key, row)

    def row_key(self, row):
        return self.table.item(row, 0).data(ROLE)

    def update_row(self, key, row=None):
        if row is None:
            row = next((index for index in range(self.table.rowCount()) if self.row_key(index) == key), None)
        if row is None:
            return
        job = self.jobs[key]
        elapsed = max(0, time.monotonic() - self.started) if key == self.current_id else 0
        eta = int(elapsed * (100 - job.progress) / job.progress) if elapsed and 0 < job.progress < 100 else None
        duration = f"{int(job.duration) // 60}:{int(job.duration) % 60:02d}  ·  " if job.duration else ""
        self.table.item(row, 3).setText(f"{duration}{job.size / 1_048_576:.2f} MiB")
        stage = self.table.item(row, 4)
        stage.setText(job.state)
        stage.setForeground(QColor(STAGE_COLORS.get(job.state, "#edf0f7")))
        stage.setToolTip(job.error or job.state)
        progress = self.table.cellWidget(row, 5)
        progress.setValue(job.progress)
        progress.setFormat(f"%p%  ·  ETA {eta}s" if eta is not None and job.state not in TERMINAL else "%p%")
        controls = self.table.cellWidget(row, 6).findChildren(QToolButton)
        controls[0].setEnabled(key != self.current_id)
        controls[1].setEnabled(key != self.current_id)
        controls[2].setEnabled(job.base is not None)
        controls[3].setEnabled(job.state in {"Failed", "Cancelled"} and key != self.current_id)

    def header_clicked(self, column):
        if column == 0:
            items = [self.table.item(row, 0) for row in range(self.table.rowCount())]
            state = Qt.CheckState.Unchecked if all(item.checkState() == Qt.CheckState.Checked for item in items) else Qt.CheckState.Checked
            for item in items:
                item.setCheckState(state)

    def checked_keys(self):
        return [self.row_key(row) for row in range(self.table.rowCount())
                if self.table.item(row, 0).checkState() == Qt.CheckState.Checked]

    def remove_selected(self):
        selected = [self.row_key(index.row()) for index in self.table.selectionModel().selectedRows()]
        self.remove_keys(selected or self.checked_keys())

    def remove_keys(self, keys):
        keys = set(keys) - {self.current_id}
        if self.editor.job is not None and any(self.jobs.get(key) is self.editor.job for key in keys):
            if self.editor.dirty:
                self.log("Save the open subtitle edits before removing that file.")
                keys = {key for key in keys if self.jobs.get(key) is not self.editor.job}
            else:
                self.editor.populate(None, [])
        self.pending = deque(entry for entry in self.pending if entry[0] not in keys)
        for row in reversed(range(self.table.rowCount())):
            key = self.row_key(row)
            if key in keys:
                del self.jobs[key]
                self.batch.pop(key, None)
                self.table.removeRow(row)
        for row in range(self.table.rowCount()):
            self.table.item(row, 1).setText(str(row + 1))
        self.update_footer()

    def start(self, keys=None, failed_only=False, edited=None):
        if self.closing:
            return
        self.sync_settings()
        if not any(control.isChecked() for control in self.output_options.values()):
            self.log("Select at least one export before starting.")
            return
        if keys is None:
            keys = tuple(self.jobs) if failed_only else self.checked_keys()
        allowed = {"Failed", "Cancelled"} if failed_only else {"Ready", "Failed", "Cancelled"}
        if edited is not None:
            allowed.add("Completed")
        selected = [key for key in keys if key != self.current_id and self.jobs[key].state in allowed]
        if not selected:
            self.log("There are no eligible files to process.")
            return
        if not self.pending and self.worker is None:
            self.batch.clear()
        snapshot = replace(self.settings, style=replace(self.settings.style))
        for key in selected:
            job = self.jobs[key]
            if edited is not None:
                job.edits = edited
            elif job.state == "Ready":
                job.edits = None
            job.state, job.progress, job.error = "Queued", 0, ""
            self.pending.append((key, snapshot, self.api_key))
            self.batch[key] = ("Queued", 0)
            self.update_row(key)
        self.persist()
        self.schedule()

    def schedule(self):
        if self.worker is not None or self.paused or self.closing:
            self.update_footer()
            return
        while self.pending:
            key, settings, secret = self.pending.popleft()
            job = self.jobs[key]
            try:
                job.base = output_base(job.source, job.root, settings.output_folder or None, settings.mirror)
                job.review = project_path(job.base)
            except (ValueError, OSError) as error:
                self.record(key, "Failed", 0, str(error))
                continue
            self.current_id = key
            self.started = time.monotonic()
            self.worker = FileWorker(job.source, job.base, settings, secret, job.edits, self.whisper, self)
            self.worker.progress.connect(self.on_progress)
            self.worker.metadata.connect(self.metadata)
            self.worker.diagnostic.connect(self.log)
            self.worker.succeeded.connect(self.on_success)
            self.worker.failed.connect(self.on_failure)
            self.worker.cancelled.connect(self.on_cancelled)
            self.worker.finished.connect(self.worker_finished)
            self.worker.start()
            self.update_row(key)
            break
        self.update_footer()

    def metadata(self, info):
        if self.current_id is not None:
            self.jobs[self.current_id].duration = info.duration
            self.update_row(self.current_id)

    def record(self, key, state, percent, error=""):
        job = self.jobs[key]
        job.state, job.progress, job.error = state, percent, error
        self.batch[key] = (state, percent)
        self.update_row(key)
        self.update_footer()

    def on_progress(self, stage, percent):
        if self.current_id is not None:
            self.record(self.current_id, stage, percent)

    def on_success(self, result):
        key = self.current_id
        job = self.jobs[key]
        job.review, job.edits = result.review, None
        self.record(key, "Completed", 100)
        self.log(f"{job.source.name} · {len(result.files)} export(s)")

    def on_failure(self, message):
        job = self.jobs[self.current_id]
        self.record(self.current_id, "Failed", job.progress, message)
        self.log(f"{job.source.name}: {message}")

    def on_cancelled(self):
        job = self.jobs[self.current_id]
        self.record(self.current_id, "Cancelled", job.progress)

    def worker_finished(self):
        key = self.current_id
        self.worker.deleteLater()
        self.worker, self.current_id = None, None
        if self.jobs[key].state not in TERMINAL:
            self.record(key, "Failed", self.jobs[key].progress, "The worker exited without a result.")
        self.update_row(key)
        self.schedule()
        self.finish_close()

    def toggle_pause(self):
        self.paused = not self.paused
        self.pause_button.setText("Resume" if self.paused else "Pause")
        if self.worker is not None:
            self.worker.control.pause(self.paused)
        self.schedule()

    def cancel_all(self):
        while self.pending:
            key, _, _ = self.pending.popleft()
            self.record(key, "Cancelled", 0)
        if self.worker is not None:
            self.worker.control.cancel()
        self.paused = False
        self.pause_button.setText("Pause")
        self.update_footer()

    def expected_review(self, job):
        return job.review or project_path(output_base(job.source, job.root, self.output_path.text() or None,
                                                      self.mirror.isChecked()))

    def open_review(self, key):
        job = self.jobs[key]
        if self.editor.job is job:
            self.tabs.setCurrentWidget(self.editor)
            return
        if self.editor.dirty:
            self.log("Save the current subtitle edits before opening another review.")
            return
        try:
            review = self.expected_review(job)
            cues = load_project(review, job.source)
        except FileNotFoundError:
            self.log("Translate the file to create a subtitle review.")
            return
        except (ValueError, OSError, TypeError) as error:
            self.log(f"Could not open subtitle review: {error}")
            return
        job.review = review
        self.editor.populate(job, cues)
        self.tabs.setCurrentWidget(self.editor)

    def save_edits(self, job, cues, render):
        key = next((key for key, item in self.jobs.items() if item is job), None)
        if key is None or key == self.current_id or job.state == "Queued":
            self.editor.error.setText("Wait for this file to finish before saving edits.")
            return
        try:
            review = self.expected_review(job)
            original = load_project(review, job.source)
            same_source = [(cue.start, cue.end, cue.chinese) for cue in original] == [
                (cue.start, cue.end, cue.chinese) for cue in cues]
            words = json.loads(review.read_text(encoding="utf-8")).get("words", []) if same_source else []
            save_project(review, job.source, cues, words)
        except (ValueError, OSError, TypeError) as error:
            self.editor.error.setText(str(error))
            return
        self.editor.populate(job, cues)
        self.editor.error.setText("Subtitle edits saved.")
        if render:
            self.tabs.setCurrentIndex(0)
            self.start(keys=[key], edited=cues)

    def open_job_output(self, key):
        job = self.jobs[key]
        if job.base:
            self.open_directory(job.base.parent)

    def log(self, message):
        self.activity.appendPlainText(message)
        first = message.splitlines()[0] if message else ""
        self.last_log.setText(first[:43] + ("…" if len(first) > 43 else ""))
        self.last_log.setToolTip(first)

    def update_footer(self):
        count = len(self.batch)
        completed = sum(stage == "Completed" for stage, _ in self.batch.values())
        value = sum(100 if stage in TERMINAL else percent for stage, percent in self.batch.values())
        self.overall.setValue(round(value / count) if count else 0)
        self.summary.setText(f"{completed} / {count} completed")
        self.queue_count.setText(f"{len(self.jobs)} file(s)")
        busy = bool(self.worker or self.pending)
        stage = "Paused" if self.paused else self.jobs[self.current_id].state if self.current_id is not None else (
            "Scanning folder…" if self.scanner is not None else "Ready")
        self.stage.setText(stage)
        self.pause_button.setEnabled(busy)
        self.cancel_button.setEnabled(busy)
        self.start_button.setEnabled(bool(self.jobs) and not self.closing)

    def closeEvent(self, event):
        if not self.closing and self.editor.dirty:
            answer = QMessageBox.question(self, "Discard unsaved edits?", "Close Shadow Translator without saving these subtitle edits?",
                                          QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
                                          QMessageBox.StandardButton.Cancel)
            if answer != QMessageBox.StandardButton.Discard:
                event.ignore()
                return
        if self.worker is not None or self.scanner is not None:
            event.ignore()
            self.closing = True
            self.cancel_all()
            self.log("Waiting for the current background operation to stop…")
            return
        self.persist()
        event.accept()

    def finish_close(self):
        if self.closing and self.worker is None and self.scanner is None:
            QTimer.singleShot(0, self.close)
