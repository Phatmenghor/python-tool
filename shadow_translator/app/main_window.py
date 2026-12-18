"""Single-file and folder workflows, queue controls, and subtitle review."""
from collections import deque
from dataclasses import dataclass, field, replace
from pathlib import Path
import json
import os
import shutil
import subprocess
import sys
import time

from PySide6.QtCore import QByteArray, QSignalBlocker, QTimer, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QFileDialog, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QMainWindow, QMessageBox, QStackedWidget,
    QTabWidget, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget,
)

from .fonts import resolve_font
from .config import Config, OUTPUT_FOLDER, SUPPORTED, VARIANTS, VIDEO, output_base, scan_inputs
from .languages import LANGUAGES
from .media_pipeline import Whisper
from .srt_utils import load_project, project_path, save_project
from .theme import QSS, STAGE_COLORS, button, muted
from .widgets.activity_log import ActivityLog
from .widgets.job_monitor import JobMonitor
from .widgets.progress import SmoothProgress, WorkProgress, format_elapsed, step_index, phase, batch_progress
from .widgets.selection import SelectionHeader, VideoCheckDelegate
from .widgets.selector import ActionSelector, ReadableSelector
from .docker_worker import DOCKER_PROJECT, docker_model_label, reviewed_override
from .widgets.settings_dialog import SettingsDialog, combo
from .widgets.subtitle_editor import SubtitleEditor
from .workers import FileWorker, ScanWorker

ROLE = Qt.ItemDataRole.UserRole
TERMINAL = {"Completed", "Failed", "Cancelled"}
INPUT_FILTER = "Supported files (" + " ".join("*" + extension for extension in sorted(SUPPORTED)) + ");;All files (*)"


class QueueTable(QTableWidget):
    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.window().remove_selected()
            event.accept()
        else:
            super().keyPressEvent(event)


@dataclass
class Job:
    source: Path
    root: Path
    size: int
    state: str = "Ready"
    timeline: dict = field(default_factory=dict)
    live: dict = field(default_factory=dict)
    cache_hits: set = field(default_factory=set)
    progress: int = 0
    duration: float = 0
    base: Path | None = None
    review: Path | None = None
    error: str = ""
    review_summary: str = ""
    exported_video: Path | None = None
    edits: list | None = None
    retranslate: bool = False
    repair_flagged: bool = False
    pair: tuple[str, str] | None = None
    detail: str = ""
    waiting: bool = False
    paused: bool = False
    cancelling: bool = False
    elapsed: float = 0.0
    last_step: int | None = None
    logged_activity: tuple = ("", -1)
    work: WorkProgress = field(default_factory=WorkProgress)
    cues_done: int = 0
    cues_total: int = 0
    steps: set = field(default_factory=set)
    notes: deque = field(default_factory=lambda: deque(maxlen=400))


class MainWindow(QMainWindow):
    def __init__(self, config=None):
        super().__init__()
        self.config = config or Config()
        self.settings = self.config.load()
        resolve_font(self.settings)
        if os.getenv("SHADOW_PORTABLE") == "1":
            self.settings.output_folder = self.settings.output_folder or "/desktop/output"
            self.settings.input_folder = self.settings.input_folder or "/desktop/input"
        self.jobs = {}
        self.job_monitors = {}
        self.next_id = 0
        self.pending = deque()
        self.batch = {}
        self.worker = None
        self.scanner = None
        self.current_id = None
        self.started = 0.0
        self.clock = QTimer(self)
        self.clock.setInterval(1000)
        self.clock.timeout.connect(self.refresh_elapsed)
        self.paused = False
        self.closing = False
        self.whisper = Whisper()
        self.can_render = bool(DOCKER_PROJECT or shutil.which("ffmpeg"))
        self.setWindowTitle("Shadow Translator")
        self.resize(1310, 820)
        self.setMinimumSize(960, 620)
        self.setAcceptDrops(True)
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
        headline.addStretch()
        headline.addWidget(muted("Video exports ready" if self.can_render else "Subtitle mode · FFmpeg needed for video exports"))
        if DOCKER_PROJECT:
            self.docker_model_status = muted(docker_model_label(self.settings.llm_model))
            self.docker_model_status.setWordWrap(True)
            headline.addWidget(self.docker_model_status)
        self.settings_button = button("Settings && Subtitle Style", self.edit_settings)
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
        if DOCKER_PROJECT:
            self.retranslate_button = button("Retranslate Selected", self.retranslate_selected)
            self.retranslate_button.setToolTip("Generate fresh translations for checked files using saved transcripts when available.")
            toolbar.addWidget(self.retranslate_button)
        toolbar.addStretch()
        self.queue_count = muted()
        self.queue_count.setObjectName("queueSummary")
        toolbar.addWidget(self.queue_count)
        page.addLayout(toolbar)
        filters = QHBoxLayout()
        self.queue_search = QLineEdit()
        self.queue_search.setPlaceholderText("Search filenames or paths")
        self.queue_search.textChanged.connect(self.refresh_queue_filters)
        filters.addWidget(self.queue_search, 1)
        self.queue_status = ReadableSelector()
        self.queue_status.setAccessibleName("Filter queue status")
        self.queue_status.addItems(["All Files", "Ready", "Queued", "In Progress", "Completed", "Failed", "Cancelled"])
        self.queue_status.currentTextChanged.connect(self.refresh_queue_filters)
        filters.addWidget(self.queue_status)
        self.select_button = button("Select Listed", self.toggle_checked)
        filters.addWidget(self.select_button)
        page.addLayout(filters)
        self.table = QueueTable(0, 7)
        self.selection_header = SelectionHeader(self.table)
        self.table.setHorizontalHeader(self.selection_header)
        self.table.setItemDelegateForColumn(0, VideoCheckDelegate(self.table))
        self.table.setMouseTracking(True)
        self.table.setHorizontalHeaderLabels(["", "#", "File Name", "Duration / Size",
                                             "Current Stage", "Progress / Time", "Actions"])
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(76)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(5, 210)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 38)
        self.selection_header.toggle_requested.connect(self.toggle_checked)
        self.table.itemChanged.connect(lambda item: self.update_footer() if item.column() == 0 else None)
        self.table.cellDoubleClicked.connect(self.preview_row)
        self.table.currentCellChanged.connect(lambda *_: self.refresh_output_preview())
        self.table.setWordWrap(True)
        self.table.setTextElideMode(Qt.TextElideMode.ElideNone)
        header.sectionResized.connect(lambda column, *_: self.table.resizeRowsToContents() if column == 2 else None)
        self.empty_queue = muted("Drop supported files here or choose Add Files.")
        self.empty_queue.setAlignment(Qt.AlignmentFlag.AlignCenter)
        page.addWidget(self.empty_queue)
        page.addWidget(self.table, 1)
        self.tabs.addTab(batch_page, "Translation Queue")
        self.editor = SubtitleEditor()
        if DOCKER_PROJECT:
            self.editor.enable_flagged_repair(self.retranslate_flagged_cues)
        self.editor.save_requested.connect(self.save_edits)
        self.tabs.addTab(self.editor, "Subtitle Review")
        outer.addWidget(self.tabs, 1)
        actions = QHBoxLayout()
        self.start_button = button("Start Translation", self.start, True)
        self.pause_button = button("Pause All", self.toggle_pause)
        self.cancel_button = button("Cancel All", self.cancel_all)
        for control in (self.start_button, self.pause_button, self.cancel_button):
            actions.addWidget(control)
        if DOCKER_PROJECT:
            actions.addWidget(button("Export MP4", self.export_selected_mp4))
            actions.addWidget(button("Preview MP4", self.preview_selected_mp4))
        self.stage = muted("Ready")
        actions.addWidget(self.stage)
        actions.addStretch()
        actions.addWidget(button("Retry Failed", lambda: self.start(failed_only=True)))
        self.activity = ActivityLog(self)
        actions.addWidget(button("Logs", self.open_activity_log))
        outer.addLayout(actions)
        footer = QHBoxLayout()
        self.summary = muted()
        footer.addWidget(self.summary)
        self.overall = SmoothProgress()
        footer.addWidget(self.overall, 1)
        outer.addLayout(footer)
        self.setCentralWidget(base)

    def open_activity_log(self):
        self.activity.open_window()
        key = self.current_id
        if key is None and self.batch:
            key = next(reversed(self.batch))
        if key in self.jobs:
            self.activity.show_job(self.jobs[key])

    def input_panel(self):
        panel = QGroupBox("Input && Output")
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
        self.output_path.textChanged.connect(self.refresh_output_preview)
        self.mirror.toggled.connect(self.refresh_output_preview)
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
        folder_controls.addWidget(button("Use Default", self.reset_output))
        layout.addLayout(folder_controls, 2, 3)
        layout.addWidget(button("Open Output Folder", self.open_output_root), 2, 4)
        self.output_preview = muted()
        self.output_preview.setWordWrap(True)
        self.output_preview.setTextFormat(Qt.TextFormat.PlainText)
        self.output_preview.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.output_preview, 3, 1, 1, 4)
        layout.setColumnStretch(1, 1)
        self.switch_mode(self.mode.currentIndex())
        return panel

    def options_panel(self):
        panel = QGroupBox("Translation && Exports")
        layout = QGridLayout(panel)
        self.source_language = ReadableSelector()
        self.source_language.setAccessibleName("Source language")
        self.source_language.addItem("Auto-detect", "auto")
        self.target_language = ReadableSelector()
        self.target_language.setAccessibleName("Target language")
        for code, (name, _, _) in LANGUAGES.items():
            self.source_language.addItem(name, code)
            self.target_language.addItem(name, code)
        self.source_language.setCurrentIndex(self.source_language.findData(self.settings.source_language))
        self.target_language.setCurrentIndex(self.target_language.findData(self.settings.target_language))
        layout.addWidget(QLabel("Source language"), 0, 0)
        layout.addWidget(self.source_language, 0, 1)
        layout.addWidget(QLabel("Target language"), 0, 2)
        layout.addWidget(self.target_language, 0, 3)
        self.variant = combo(VARIANTS, self.settings.variant)
        self.variant_label = QLabel("Chinese script")
        self.advanced_options = QWidget()
        advanced = QGridLayout(self.advanced_options)
        advanced.setContentsMargins(0, 0, 0, 0)
        advanced.addWidget(self.variant_label, 0, 0)
        advanced.addWidget(self.variant, 0, 1, 1, 2)
        self.model_summary = muted(f"Whisper {self.settings.model}  ·  " + (docker_model_label(self.settings.llm_model) if DOCKER_PROJECT else self.settings.engine))
        self.model_summary.setWordWrap(True)
        advanced.addWidget(self.model_summary, 1, 0, 1, 3)
        self.export_preset = ReadableSelector()
        self.export_preset.setAccessibleName("Export preset")
        layout.addWidget(QLabel("Export"), 1, 0)
        if DOCKER_PROJECT:
            output_format = muted("One MP4 per video · One SRT for audio or subtitle input")
            output_format.setWordWrap(True)
            layout.addWidget(output_format, 1, 1, 1, 2)
        else:
            self.export_preset.addItems(["Subtitles Only", "Custom Exports"])
            if self.can_render:
                self.export_preset.addItems(["Subtitled Video", "Voiceover"])
            layout.addWidget(self.export_preset, 1, 1, 1, 2)
        advanced_button = QToolButton()
        advanced_button.setText("Advanced Options")
        advanced_button.setCheckable(True)
        advanced_button.toggled.connect(self.advanced_options.setVisible)
        layout.addWidget(advanced_button, 1, 3)
        layout.addWidget(self.advanced_options, 2, 0, 1, 4)
        self.advanced_options.hide()
        self.output_options = {}
        options = [
            ("hard", "Burned-in Subtitle MP4"), ("khmer", "Translated SRT"), ("bilingual", "Bilingual SRT"),
            ("soft", "Selectable Subtitle MP4"), ("chinese", "Source SRT"), ("dubbing", "Voiceover Audio or Video"),
        ]
        for index, (key, title) in enumerate(options):
            checkbox = QCheckBox(title)
            if DOCKER_PROJECT and key == "dubbing":
                checkbox.setText("Translated voiceover")
                checkbox.setToolTip("Replace the original audio with narration in the selected target language. Khmer supports a cached offline voice.")
                checkbox.setChecked(self.settings.docker_voiceover)
                self.output_options[key] = checkbox
                layout.addWidget(checkbox, 3, 0, 1, 4)
                continue
            available = not DOCKER_PROJECT and (self.can_render or key not in {"hard", "soft", "dubbing"})
            checkbox.setChecked(available and getattr(self.settings, key))
            checkbox.setVisible(available)
            checkbox.setEnabled(available)
            self.output_options[key] = checkbox
            advanced.addWidget(checkbox, 2 + index // 3, index % 3)
            checkbox.toggled.connect(self.sync_export_preset)
        if not DOCKER_PROJECT and not any(box.isChecked() for box in self.output_options.values()):
            self.apply_export_preset("Subtitles Only")
        self.export_preset.currentTextChanged.connect(self.apply_export_preset)
        self.sync_export_preset()
        self.source_language.currentIndexChanged.connect(self.update_language_controls)
        self.update_language_controls()
        return panel

    def update_language_controls(self, *_):
        chinese = self.source_language.currentData() == "zh"
        self.variant.setVisible(chinese)
        self.variant_label.setVisible(chinese)

    export_presets = {
        "Subtitles Only": {"khmer", "bilingual"},
        "Subtitled Video": {"hard", "khmer", "bilingual"},
        "Voiceover": {"dubbing", "khmer", "bilingual"},
    }

    def apply_export_preset(self, name):
        enabled = self.export_presets.get(name)
        if enabled is not None:
            for key, checkbox in self.output_options.items():
                with QSignalBlocker(checkbox):
                    checkbox.setChecked(key in enabled)

    def sync_export_preset(self, *_):
        enabled = {key for key, control in self.output_options.items() if control.isChecked()}
        name = next((name for name, values in self.export_presets.items() if values == enabled), "Custom Exports")
        with QSignalBlocker(self.export_preset):
            self.export_preset.setCurrentText(name)

    def switch_mode(self, index):
        self.input_stack.setCurrentIndex(index)
        self.recursive.setEnabled(index == 1)

    def edit_settings(self):
        self.sync_settings()
        dialog = SettingsDialog(self.settings, self)
        if dialog.exec():
            self.settings = dialog.settings
            if DOCKER_PROJECT:
                self.docker_model_status.setText(docker_model_label(self.settings.llm_model))
            self.model_summary.setText(f"Whisper {self.settings.model}  ·  " + (docker_model_label(self.settings.llm_model) if DOCKER_PROJECT else self.settings.engine))
            self.persist()

    def sync_settings(self):
        self.settings.batch = self.mode.currentIndex() == 1
        self.settings.input_file = self.file_path.text()
        self.settings.input_folder = self.folder_path.text()
        self.settings.output_folder = self.output_path.text()
        self.settings.recursive = self.recursive.isChecked()
        self.settings.mirror = self.mirror.isChecked()
        self.settings.variant = VARIANTS[self.variant.currentIndex()]
        previous_language = self.settings.target_language
        self.settings.source_language, self.settings.target_language = self.current_pair()
        resolve_font(self.settings, previous_language)

        self.settings.geometry = bytes(self.saveGeometry().toBase64()).decode("ascii")
        for name, control in self.output_options.items():
            setattr(self.settings, name, control.isChecked())
        if DOCKER_PROJECT:
            self.settings.docker_voiceover = self.settings.dubbing

    def current_pair(self):
        return self.source_language.currentData(), self.target_language.currentData()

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
        return "/desktop/input" if os.getenv("SHADOW_PORTABLE") == "1" else str(Path.home())

    def reset_output(self):
        self.output_path.setText("/desktop/output" if os.getenv("SHADOW_PORTABLE") == "1" else "")

    def choose_output(self):
        path = QFileDialog.getExistingDirectory(self, "Choose an output folder", self.output_path.text() or self.input_start())
        if path:
            if os.getenv("SHADOW_PORTABLE") == "1" and not Path(path).resolve().is_relative_to("/desktop/output"):
                QMessageBox.warning(self, "Output folder", "Choose a folder inside /desktop/output.")
                return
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
        self.table.setCellWidget(row, 5, SmoothProgress())
        actions = ActionSelector("File Actions")
        actions.setAccessibleName(f"Actions for {job.source.name}")
        actions.add_command("Review Subtitles", lambda: self.open_review(key))
        if DOCKER_PROJECT and job.source.suffix.lower() in VIDEO:
            actions.add_command("Export MP4", lambda: self.export_saved_mp4(key))
            actions.add_command("Retranslate This File", lambda: self.start(keys=[key], retranslate=True))
            actions.add_command("Preview MP4", lambda: self.preview_saved_mp4(key))
        actions.add_command("Open Output Folder", lambda: self.open_job_output(key))
        actions.add_command("Pause This File", lambda: self.set_file_paused(key, True))
        actions.add_command("Resume This File", lambda: self.set_file_paused(key, False))
        actions.add_command("Cancel This File", lambda: self.cancel_file(key))
        actions.add_command("Retry This File", lambda: self.start(keys=[key], failed_only=True))
        actions.add_command("Remove This File", lambda: self.remove_keys([key]))
        controls = QWidget()
        tools = QHBoxLayout(controls)
        tools.setContentsMargins(4, 0, 4, 0)
        view = button("View", lambda: self.open_monitor(key))
        view.setAccessibleName(f"View monitor for {job.source.name}")
        tools.addWidget(view)
        tools.addWidget(actions)
        self.table.setCellWidget(row, 6, controls)
        self.table.resizeRowToContents(row)
        self.update_row(key, row)

    def row_key(self, row):
        return self.table.item(row, 0).data(ROLE)

    def update_row(self, key, row=None):
        if row is None:
            row = next((index for index in range(self.table.rowCount()) if self.row_key(index) == key), None)
        if row is None:
            return
        job = self.jobs[key]
        duration = f"{int(job.duration) // 60}:{int(job.duration) % 60:02d}  ·  " if job.duration else ""
        self.table.item(row, 3).setText(f"{duration}{job.size / 1_048_576:.2f} MiB")
        stage = self.table.item(row, 4)
        status = "Repairing subtitles" if job.work.label == "Repairing flagged subtitles" else job.state
        stage.setText("Cancelling…" if job.cancelling else "Paused" if job.paused else status)
        if job.state == "Completed" and "Voice warning" in job.live:
            stage.setText("Completed · Check audio")
        stage.setForeground(QColor(STAGE_COLORS.get(job.state, "#edf0f7")))
        stage.setToolTip(job.live.get("Voice warning") or job.error or (job.detail if job.state not in TERMINAL else job.review_summary) or job.state)
        progress = self.table.cellWidget(row, 5)
        progress.setValue(job.progress)
        active = key == self.current_id and job.state not in TERMINAL
        progress.setToolTip(f"{job.detail}\n{job.work.timing(job.elapsed)}" if active else job.error or job.state)
        if active and job.work.total > 0:
            units = "" if job.work.media else " files" if job.state == "Saving Files" else " cues"
            stage.setText(stage.text() + f"\n{job.work.done/job.work.total:.1%}" + ("" if job.progress else f" · {job.work.counts}{units}"))
            timing = job.work.timing(job.elapsed).replace(" · ", "\n")
            self.table.item(row, 3).setText(self.table.item(row, 3).text() + "\n" + timing)
            progress.setFormat(f"Overall %p% · {job.work.counts}{units}" if job.progress else "Overall calculating…")
            self.table.resizeRowToContents(row)
        else:
            progress.setFormat(f"%p%  ·  {format_elapsed(job.elapsed)}" if active else "%p%")
        controls = self.table.cellWidget(row, 6).findChild(ActionSelector)
        controls.set_command_enabled("Review Subtitles", key != self.current_id)
        if DOCKER_PROJECT and job.source.suffix.lower() in VIDEO:
            controls.set_command_enabled("Export MP4", key != self.current_id and job.state != "Queued")
            controls.set_command_enabled("Retranslate This File", key != self.current_id and job.state in TERMINAL)
        controls.set_command_enabled("Remove This File", key != self.current_id)
        controls.set_command_enabled("Open Output Folder", job.base is not None)
        controls.set_command_enabled("Retry This File", job.state in {"Failed", "Cancelled"} and key != self.current_id)
        can_pause = active and not job.cancelling and not self.paused
        can_cancel = (active or job.state == "Queued") and not job.cancelling
        controls.set_command_enabled("Pause This File", can_pause and not job.paused)
        controls.set_command_enabled("Resume This File", can_pause and job.paused)
        controls.set_command_enabled("Cancel This File", can_cancel)
        self.apply_queue_row_filter(row)
        if key in self.job_monitors:
            monitor = self.job_monitors[key]
            monitor.set_job_controls(can_pause, can_cancel, key != self.current_id)
            monitor.refresh()

    def open_monitor(self, key):
        dialog = self.job_monitors.get(key)
        if dialog is None:
            dialog = JobMonitor(self.jobs[key], self, retry=lambda: self.start([key], failed_only=True),
                                settings=self.edit_settings,
                                pause=lambda: self.set_file_paused(key, not self.jobs[key].paused),
                                cancel=lambda: self.cancel_file(key),
                                remove=lambda: self.remove_keys([key]))
            self.job_monitors[key] = dialog
            dialog.finished.connect(lambda _: self.job_monitors.pop(key, None))
            self.update_row(key)
        dialog.showNormal()
        dialog.raise_()
        dialog.activateWindow()

    def preview_row(self, row, column):
        if column == 2 and self.row_key(row) != self.current_id:
            self.open_review(self.row_key(row))

    def apply_queue_row_filter(self, row):
        job = self.jobs[self.row_key(row)]
        query = self.queue_search.text().strip().casefold()
        status = self.queue_status.currentText()
        match = status == "All Files" or status == job.state or (
            status == "In Progress" and job.state not in TERMINAL | {"Queued", "Ready"}
        )
        self.table.setRowHidden(row, not (match and query in str(job.source).casefold()))

    def refresh_queue_filters(self, *_):
        for row in range(self.table.rowCount()):
            self.apply_queue_row_filter(row)
        self.update_footer()

    def visible_rows(self):
        return [row for row in range(self.table.rowCount()) if not self.table.isRowHidden(row)]

    def toggle_checked(self):
        items = [self.table.item(row, 0) for row in self.visible_rows()]
        state = (Qt.CheckState.Unchecked if all(item.checkState() == Qt.CheckState.Checked for item in items)
                 else Qt.CheckState.Checked)
        with QSignalBlocker(self.table):
            for item in items:
                item.setCheckState(state)
        self.update_footer()

    def checked_keys(self):
        return [self.row_key(row) for row in self.visible_rows()
                if self.table.item(row, 0).checkState() == Qt.CheckState.Checked]

    def refresh_output_preview(self, *_):
        if not hasattr(self, "table"):
            return
        row = self.table.currentRow()
        job = self.jobs.get(self.row_key(row)) if row >= 0 and self.table.item(row, 0) else next(iter(self.jobs.values()), None)
        try:
            if job is None:
                root = self.output_path.text().strip() or str(Path(self.input_start()) / OUTPUT_FOLDER)
            else:
                root = str(output_base(job.source, job.root, self.output_path.text().strip() or None,
                                       self.mirror.isChecked(), self.current_pair()).parent)
            self.output_preview.setText(f"Output preview: {root}")
        except (ValueError, OSError) as error:
            self.output_preview.setText(str(error))

    def remove_selected(self):
        selected = [self.row_key(index.row()) for index in self.table.selectionModel().selectedRows()
                    if not self.table.isRowHidden(index.row())]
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
                if key in self.job_monitors:
                    self.job_monitors[key].close()
                del self.jobs[key]
                self.batch.pop(key, None)
                self.table.removeRow(row)
        for row in range(self.table.rowCount()):
            self.table.item(row, 1).setText(str(row + 1))
        self.update_footer()

    def retranslate_selected(self):
        self.start(keys=self.checked_keys(), retranslate=True)

    def start(self, keys=None, failed_only=False, edited=None, retranslate=False, repair_flagged=False):
        if self.closing:
            return
        self.sync_settings()
        if not DOCKER_PROJECT and not any(control.isChecked() for control in self.output_options.values()):
            self.log("Select at least one export before starting.")
            return
        if keys is None:
            keys = tuple(self.jobs) if failed_only else self.checked_keys()
        allowed = {"Failed", "Cancelled"} if failed_only else {"Ready", "Failed", "Cancelled"}
        if edited is not None or retranslate or (DOCKER_PROJECT and not failed_only):
            allowed.add("Completed")
        pair = self.current_pair()
        selected = [key for key in keys if key != self.current_id and (
            self.jobs[key].state in allowed
            or (not failed_only and self.jobs[key].state == "Completed" and self.jobs[key].pair != pair)
        )]
        if edited is None and self.editor.dirty and any(self.jobs[key] is self.editor.job for key in selected):
            self.log("Save the open subtitle edits before translating that file again.")
            return
        if not selected:
            self.log("There are no eligible files to process.")
            return
        if not self.pending and self.worker is None:
            self.batch.clear()
        for key in selected:
            job = self.jobs[key]
            previous_pair = job.pair
            job_pair = job.pair if job.pair and (edited is not None or failed_only) else pair
            if edited is None and failed_only and job_pair[0] == "auto" and pair[0] != "auto":
                job_pair = (pair[0], job_pair[1])
            approved = None
            if DOCKER_PROJECT and edited is None and not retranslate:
                try:
                    current_review, _ = self.saved_review_location(job)
                except (OSError, ValueError):
                    current_review = None
                approved = reviewed_override(DOCKER_PROJECT, job.source, job_pair, current_review)
                if approved:
                    job_pair, approved_cues = approved
            snapshot = replace(self.settings, style=replace(self.settings.style),
                               source_language=job_pair[0], target_language=job_pair[1])
            resolve_font(snapshot, self.settings.target_language)
            if job.pair != job_pair:
                job.edits = None
                job.progress = 0
            job.pair = job_pair
            job.retranslate = retranslate
            job.repair_flagged = repair_flagged
            if edited is None and self.editor.job is job:
                self.editor.populate(None, [])
            if edited is not None:
                job.edits = edited
            elif approved:
                job.edits = approved_cues
            elif job.state == "Ready" or retranslate:
                job.edits = None
            elif previous_pair == job_pair and job.edits is None and job.review and job.review.is_file():
                try:
                    job.edits = load_project(job.review, job.source)
                    self.log(f"{job.source.name} · Reusing the saved subtitles")
                except (ValueError, OSError, TypeError):
                    job.edits = None
            job.state, job.progress, job.error = "Queued", 0, ""
            job.detail, job.waiting, job.paused, job.elapsed = "", False, False, 0
            job.work = WorkProgress()
            job.last_step = None
            job.logged_activity = ("", -1)
            job.cues_done, job.cues_total = 0, 0
            job.cancelling = False
            job.review_summary = ""
            job.steps.clear()
            job.timeline.clear()
            job.live.clear()
            job.cache_hits.clear()
            job.live["Model"] = f"Whisper {snapshot.model} · {snapshot.llm_model or docker_model_label()}"
            job.notes.clear()
            job.notes.append("Queued")
            self.activity.append(f"{job.source.name} · Queued", job_key=key, stage="Queued")
            if approved:
                message = f"Using {len(approved_cues):,} saved corrected subtitles"
                job.notes.append(message)
                self.log(f"{job.source.name} · {message}")
            self.pending.append((key, snapshot))
            self.batch[key] = ("Queued", 0)
            self.update_row(key)
        self.persist()
        self.schedule()

    def schedule(self):
        if self.worker is not None or self.paused or self.closing:
            self.update_footer()
            return
        while self.pending:
            key, settings = self.pending.popleft()
            job = self.jobs[key]
            try:
                job.base = output_base(job.source, job.root, settings.output_folder or None, settings.mirror, job.pair)
                job.review = project_path(job.base, job.pair or self.current_pair())
            except (ValueError, OSError) as error:
                self.record(key, "Failed", 0, str(error))
                continue
            self.current_id = key
            self.started = time.monotonic()
            self.worker = FileWorker(job.source, job.base, settings, job.edits, self.whisper, self)
            self.worker.job_id = key + 1
            self.worker.retranslate = job.retranslate
            self.worker.repair_flagged = job.repair_flagged
            self.worker.progress.connect(self.on_progress)
            self.worker.activity.connect(self.on_activity)
            self.worker.metadata.connect(self.metadata)
            self.worker.diagnostic.connect(self.log_job)
            self.worker.succeeded.connect(self.on_success)
            self.worker.failed.connect(self.on_failure)
            self.worker.cancelled.connect(self.on_cancelled)
            self.worker.finished.connect(self.worker_finished)
            self.clock.start()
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
        if job.state != state:
            if key == self.current_id and self.started and not job.paused:
                job.elapsed = time.monotonic() - self.started
            previous = job.timeline.get(phase(job.state))
            if previous and previous["status"] == "Running":
                previous.update(status=state if state in {"Failed", "Cancelled"} else "Completed",
                                duration=job.elapsed - previous["start"])
            if phase(job.state) == 6 and previous and job.work.total > 0 and len(job.cache_hits) == job.work.total and state not in {"Failed", "Cancelled"}:
                previous["status"] = "Cached"
            index = phase(state)
            if index is not None:
                job.timeline[index] = dict(start=job.elapsed, time=time.strftime("%H:%M:%S"),
                                           status="Completed" if state == "Completed" else "Running")
            job.work = WorkProgress()
            job.detail, job.waiting = "", False
            job.logged_activity = ("", -1)
            detail = f"{state} · {percent}%"
            if error:
                detail += f" · {error}"
            job.notes.append(detail)
            self.activity.append(f"{job.source.name} · {detail}", job_key=key, stage=state)
        step = step_index(state)
        if step is not None:
            job.last_step = step
            job.steps.add(step)
        if state in TERMINAL:
            if key == self.current_id:
                self.refresh_elapsed()
            job.paused, job.waiting, job.cancelling = False, False, False
        job.state, job.progress, job.error = state, percent, error
        self.batch[key] = (state, percent)
        if key == self.current_id:
            self.activity.show_job(job)
        self.update_row(key)
        self.update_footer()

    def on_progress(self, stage, percent):
        if self.current_id is not None:
            current = self.jobs[self.current_id]
            percent = 100 if stage == "Completed" else min(99, max(current.progress, percent))
            self.record(self.current_id, stage, percent)

    def on_activity(self, label, done, total):
        if self.current_id is None:
            return
        job = self.jobs[self.current_id]
        if self.started and not job.paused:
            job.elapsed = time.monotonic() - self.started
        job.work.record(label, done, total, job.elapsed)
        job.detail = job.work.summary()
        entry = job.timeline.get(phase(job.state))
        if entry is not None:
            entry["units"] = job.work.counts if total > 0 else ""
            entry["fraction"] = job.work.done / total if total > 0 else None
        if label == "Translating subtitle cues" and total > 0:
            job.cues_done, job.cues_total = job.work.done, total
        job.waiting = total <= 0
        # Log each completed cue. Keep high-frequency media timestamps throttled.
        if total > 0 and not job.work.media:
            milestone = job.work.done
        else:
            milestone = min(done, total) * 10 // total if total > 0 else -1
        if (label, milestone) != job.logged_activity:
            job.logged_activity = (label, milestone)
            self.log_job(job.detail)
        self.activity.show_job(job)
        self.update_row(self.current_id)
        self.update_footer()

    def refresh_elapsed(self):
        if self.current_id is not None:
            job = self.jobs[self.current_id]
            if self.started and not job.paused and job.state not in TERMINAL:
                job.elapsed = time.monotonic() - self.started
            if (not job.paused and job.work.label and job.elapsed - job.work.updated >= 120
                    and not job.waiting and job.state not in TERMINAL):
                job.waiting = True
                self.log_job("Warning: no work reported for two minutes. Check Docker and model logs. Cancel and retry to resume from a checkpoint.")
            self.activity.show_job(job)
            self.update_row(self.current_id)

    def on_success(self, result):
        key = self.current_id
        job = self.jobs[key]
        job.review, job.edits = result.review, None
        job.exported_video = next((path for path in result.files if path.suffix.lower() == ".mp4"), job.exported_video)
        if self.editor.job is job and (not self.editor.dirty or job.repair_flagged) and job.review.is_file():
            try:
                self.editor.populate(job, load_project(job.review, job.source))
            except (ValueError, OSError, TypeError) as error:
                self.log(f"Could not refresh the subtitle review: {error}")
        self.record(key, "Completed", 100)
        if len(result.files) == 1:
            self.log_job(f"Saved {result.files[0].name}")
        else:
            self.log_job(f"{len(result.files)} export(s) saved")

    def on_failure(self, message):
        job = self.jobs[self.current_id]
        self.record(self.current_id, "Failed", job.progress, message)
        self.log_job(message)

    def on_cancelled(self):
        job = self.jobs[self.current_id]
        self.record(self.current_id, "Cancelled", job.progress)

    def worker_finished(self):
        self.clock.stop()
        key = self.current_id
        self.worker.deleteLater()
        self.worker, self.current_id = None, None
        if self.jobs[key].state not in TERMINAL:
            self.record(key, "Failed", self.jobs[key].progress, "The worker exited without a result.")
        self.update_row(key)
        if self.editor.job is self.jobs[key]:
            self.editor.set_available(True)
        self.schedule()
        self.finish_close()

    def set_file_paused(self, key, paused):
        if key != self.current_id or self.worker is None or (self.paused and not paused):
            return
        job = self.jobs[key]
        if job.state in TERMINAL or job.cancelling or job.paused == paused:
            return
        if paused:
            job.elapsed = time.monotonic() - self.started
        else:
            self.started = time.monotonic() - job.elapsed
        job.paused = paused
        self.worker.control.pause(paused)
        self.log_job("Pause requested" if paused else "Resumed")
        self.activity.show_job(job)
        self.update_row(key)
        self.update_footer()

    def toggle_pause(self):
        self.paused = not self.paused
        self.pause_button.setText("Resume All" if self.paused else "Pause All")
        if self.worker is not None:
            self.set_file_paused(self.current_id, self.paused)
            self.update_row(self.current_id)
        self.schedule()

    def cancel_file(self, key):
        job = self.jobs[key]
        if job.state in TERMINAL or job.cancelling:
            return
        if key == self.current_id and self.worker is not None:
            job.cancelling = True
            self.worker.control.cancel()
            self.log_job("Cancellation requested")
            self.activity.show_job(job)
            self.update_row(key)
            self.update_footer()
        elif job.state == "Queued":
            self.pending = deque(entry for entry in self.pending if entry[0] != key)
            self.record(key, "Cancelled", 0)

    def cancel_all(self):
        self.paused = False
        self.pause_button.setText("Pause All")
        while self.pending:
            key, _ = self.pending.popleft()
            self.record(key, "Cancelled", 0)
        if self.current_id is not None:
            self.cancel_file(self.current_id)
        self.update_footer()

    def expected_review(self, job):
        pair = job.pair or self.current_pair()
        return job.review or project_path(output_base(job.source, job.root, self.output_path.text() or None,
                                                      self.mirror.isChecked(), pair), pair)

    def saved_review_location(self, job):
        pair = job.pair or self.current_pair()
        review = self.expected_review(job)
        if review.is_file() or job.pair or pair[0] not in {"auto", "zh"}:
            return review, pair
        alternate = ("zh" if pair[0] == "auto" else "auto", pair[1])
        base = output_base(job.source, job.root, self.output_path.text() or None, self.mirror.isChecked(), alternate)
        fallback = project_path(base, alternate)
        return (fallback, alternate) if fallback.is_file() else (review, pair)

    def selected_video_key(self):
        row = self.table.currentRow()
        if row >= 0:
            return self.row_key(row)
        return next(iter(self.jobs)) if len(self.jobs) == 1 else None

    def export_selected_mp4(self):
        key = self.selected_video_key()
        if key is None:
            self.log("Select a video in the queue to export its MP4.")
        else:
            self.export_saved_mp4(key)

    def preview_selected_mp4(self):
        key = self.selected_video_key()
        if key is None:
            self.log("Select a video in the queue to preview its MP4.")
        else:
            self.preview_saved_mp4(key)

    def preview_saved_mp4(self, key):
        job = self.jobs[key]
        path = job.exported_video
        if path is None or not path.is_file():
            try:
                review, pair = self.saved_review_location(job)
                suffix_length = len(project_path(Path("video"), pair).name) - len("video")
                name = review.name[:-suffix_length] + f".hard-{pair[1]}.mp4"
                path = review.with_name(name)
            except (OSError, ValueError) as error:
                self.log(f"Could not locate the video export: {error}")
                return
        if not path.is_file():
            QMessageBox.information(self, "Preview MP4", "Export this video as an MP4 before opening its preview.")
            return
        from .widgets.video_preview import VideoPreview

        preview = VideoPreview(path, self)
        preview.show()

    def export_saved_mp4(self, key):
        job = self.jobs[key]
        if key == self.current_id or job.state == "Queued":
            self.log("Wait for this video to finish before exporting.")
            return
        if job.source.suffix.lower() not in VIDEO:
            self.log("Select a video file to export an MP4.")
            return
        if self.editor.job is job and self.editor.dirty:
            self.log("Save your subtitle edits before exporting the video.")
            return
        try:
            review, pair = self.saved_review_location(job)
            cues = load_project(review, job.source)
        except FileNotFoundError:
            self.log(f"{job.source.name} · Translate this video first to create saved subtitles.")
            return
        except (ValueError, OSError, TypeError) as error:
            self.log(f"Could not export saved subtitles: {error}")
            return
        job.review, job.pair = review, pair
        self.log(f"{job.source.name} · Exporting MP4 using saved subtitles")
        self.start(keys=[key], edited=cues)

    def open_review(self, key):
        job = self.jobs[key]
        if self.editor.job is job:
            self.tabs.setCurrentWidget(self.editor)
            return
        if self.editor.dirty:
            self.log("Save the current subtitle edits before opening another review.")
            return
        try:
            review, pair = self.saved_review_location(job)
            cues = load_project(review, job.source)
        except FileNotFoundError:
            self.log("Translate the file to create a subtitle review.")
            return
        except (ValueError, OSError, TypeError) as error:
            self.log(f"Could not open subtitle review: {error}")
            return
        job.review = review
        job.pair = pair
        self.editor.populate(job, cues)
        self.tabs.setCurrentWidget(self.editor)

    def retranslate_flagged_cues(self):
        job = self.editor.job
        if job is None or job.state == "Queued":
            return
        key = next((key for key, value in self.jobs.items() if value is job), None)
        if key is None or key == self.current_id:
            return
        try:
            cues = self.editor.collect()
        except ValueError as error:
            self.editor.error.setText(str(error))
            return
        self.start(keys=[key], edited=cues, repair_flagged=True)
        self.editor.set_available(False)
        self.editor.error.setText("Flagged subtitle repair queued.")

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

    def log_job(self, message):
        if self.current_id is None:
            self.log(message)
            return
        job = self.jobs[self.current_id]
        if message in ("Using cached transcription", "Using saved translation"):
            job.timeline[3 if "transcription" in message else 4] = {"status": "Cached"}
        if message.startswith("Using cached voice clips"):
            job.live["Voice"] = message
            job.cache_hits.add(message.rpartition("#")[-1])
        if message.startswith("Cue #"):
            job.live["Dialogue"] = message
        if message.startswith("Local Qwen model:"):
            job.live["Model"] = f"Whisper {self.settings.model} · {message.split(': ', 1)[1]}"
        if message.startswith("FFmpeg ") and "=" in message:
            name, value = message.split("=", 1)
            job.live[name] = value
            return
        job.notes.append(message)
        if message.startswith("Narration cue #") and "silent" in message:
            job.live["Voice warning"] = "Missing narration · see Logs"
            job.review_summary = job.live["Voice warning"]
        if message.startswith("Voiceover unavailable:"):
            job.live["Voice warning"] = "No narration · original audio retained"
        if message.startswith(("Subtitle review:", "Voiceover unavailable:")):
            job.review_summary = message
        if message.startswith(("Provider rate limit", "Translation request failed", "Voiceover cue #")):
            job.detail, job.waiting = message, True
            job.work.updated = job.elapsed
            self.activity.show_job(job)
        monitor = self.job_monitors.get(self.current_id)
        if monitor is not None:
            monitor.refresh()
        self.activity.append(f"{job.source.name} · {message}", cue_warning=message.startswith("Review cue #"))

    def log(self, message):
        self.activity.append(message)

    def update_footer(self):
        count = len(self.batch)
        completed = sum(stage == "Completed" for stage, _ in self.batch.values())
        self.overall.setValue(batch_progress(self.batch, self.jobs))
        self.overall.setFormat("Calculating…" if count and not self.overall.value() and self.current_id is not None else "%p%")
        failed = sum(stage == "Failed" for stage, _ in self.batch.values())
        cancelled = sum(stage == "Cancelled" for stage, _ in self.batch.values())
        self.summary.setText(f"{completed} / {count} completed · {failed} failed · {cancelled} cancelled")
        self.activity.batch.setText(f"Batch · {self.overall.text()} · {self.summary.text()}")
        visible = len(self.visible_rows())
        checked = len(self.checked_keys())
        state = Qt.CheckState.Unchecked
        if checked:
            state = Qt.CheckState.Checked if checked == visible else Qt.CheckState.PartiallyChecked
        self.selection_header.update_selection(state, bool(visible))
        self.select_button.setText("Deselect Listed" if state == Qt.CheckState.Checked else "Select Listed")
        self.select_button.setEnabled(bool(visible))
        self.queue_count.setText(f"{checked:,} checked · {visible:,} listed / {len(self.jobs):,} total")
        self.empty_queue.setVisible(not visible)
        self.empty_queue.setText("No files match the current filters." if self.jobs else "Drop supported files here or choose Add Files.")
        self.refresh_output_preview()
        busy = bool(self.worker or self.pending)
        stage = "Paused" if self.paused else self.jobs[self.current_id].state if self.current_id is not None else (
            "Scanning folder…" if self.scanner is not None else "Ready")
        if self.current_id is not None and not self.paused:
            job = self.jobs[self.current_id]
            if job.state not in TERMINAL:
                stage = "Cancelling…" if job.cancelling else "Paused" if job.paused else stage
                if job.work.total > 0:
                    stage += f" · {job.work.done / job.work.total:.1%}"
                elif job.progress:
                    stage += f" · Overall {job.progress}%"
        self.stage.setText(stage)
        self.pause_button.setEnabled(busy)
        self.cancel_button.setEnabled(busy)
        self.start_button.setEnabled(bool(checked) and not self.closing)
        if DOCKER_PROJECT:
            eligible = any(key != self.current_id and self.jobs[key].state != "Queued" for key in self.checked_keys())
            self.retranslate_button.setEnabled(eligible and not self.closing)

    def dragEnterEvent(self, event):
        if any(url.isLocalFile() and Path(url.toLocalFile()).suffix.lower() in SUPPORTED
               for url in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        added = False
        for url in event.mimeData().urls():
            if url.isLocalFile():
                try:
                    source, = scan_inputs(url.toLocalFile())
                except (ValueError, OSError):
                    continue
                self.add_sources(source.parent, [source])
                added = True
        if added:
            self.tabs.setCurrentIndex(0)
            event.acceptProposedAction()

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
