"""List submitted sources and retain their live state for profile windows."""
from dataclasses import replace

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QFileDialog, QFrame, QHeaderView, QHBoxLayout, QLabel, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout,
)

from ..config import QUALITIES
from ..theme import progress_bar
from ..workers import DOWNLOAD_UNAVAILABLE, FetchProgress
from .download_stats import download_stats
from .selector import ActionSelector, ReadableSelector

TERMINAL = {"Finished", "Failed", "Cancelled"}
FETCH, VIDEOS, FILES, PROGRESS, VIEW = range(1, 6)


class FetchMonitor(QFrame):
    view_requested = Signal(str)
    source_updated = Signal()
    download_all_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        self.entries = {}
        self.batch = ()
        self.rows = {}
        layout = QVBoxLayout(self)
        heading = QHBoxLayout()
        heading.addWidget(QLabel("Profiles & Links"))
        heading.addStretch()
        self.quality = ReadableSelector()
        self.quality.setAccessibleName("Quality for all profiles")
        self.quality.addItem("Use Profile Quality", "")
        for quality in QUALITIES:
            self.quality.addItem(quality, quality)
        heading.addWidget(self.quality)
        self.output_root = ""
        self.output = ActionSelector("Output Folder")
        self.output.add_command("Choose Output for All Profiles…", self.choose_output)
        self.output.add_command("Use Profile Output Folders", lambda: self.set_output(""))
        heading.addWidget(self.output)
        self.download_all = QPushButton("Download All Profiles")
        self.download_all.setObjectName("primary")
        self.download_all.setToolTip("Download eligible videos across all profiles and links in this workspace.")
        self.download_all.clicked.connect(self.download_all_requested.emit)
        heading.addWidget(self.download_all)
        layout.addLayout(heading)
        self.output_label = QLabel()
        self.output_label.setWordWrap(True)
        self.output_label.setTextFormat(Qt.TextFormat.PlainText)
        self.output_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.output_label)
        self.set_output("")
        self.totals = QLabel()
        self.totals.setWordWrap(True)
        layout.addWidget(self.totals)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Profile / Playlist / Link", "Fetch Status", "Videos", "Files Saved / Queued",
                                              "Download Progress", ""])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in (FETCH, VIDEOS, FILES, PROGRESS, VIEW):
            self.table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(True)
        self.table.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.table.cellDoubleClicked.connect(self.open_row)
        self.table.horizontalHeader().sectionResized.connect(self.resize_rows)
        layout.addWidget(self.table)
        self.update_downloads([])

    def choose_output(self):
        path = QFileDialog.getExistingDirectory(self, "Choose output folder for this batch", self.output_root)
        if path:
            self.set_output(path)

    def set_output(self, path):
        self.output_root = path
        self.output_label.setText(f"Batch output: {path}" if path else "Output: each profile’s folder and layout")
        self.output.set_command_enabled("Use Profile Output Folders", bool(path))

    def begin(self, urls):
        self.batch = tuple(dict.fromkeys(urls))
        self.show()
        for url in self.batch:
            existing = self.entries.get(url)
            self.update_source(FetchProgress(url, title=existing.title if existing else ""))

    def update_source(self, state):
        self.entries[state.url] = state
        row = self.rows.get(state.url)
        if row is None:
            row = self.table.rowCount()
            self.rows[state.url] = row
            self.table.insertRow(row)
            item = QTableWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, state.url)
            item.setToolTip(state.url)
            self.table.setItem(row, 0, item)
            view = QPushButton("View")
            view.setAccessibleName(f"Open profile for {state.url}")
            view.clicked.connect(lambda checked=False, source=state.url: self.view_requested.emit(source))
            self.table.setCellWidget(row, VIEW, view)
            for column in (FETCH, VIDEOS, FILES):
                item = QTableWidgetItem()
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row, column, item)
            bar = progress_bar()
            bar.setMinimumWidth(145)
            bar.setMaximumHeight(26)
            bar.setFormat("%v / %m (%p%)")
            bar.setAlignment(Qt.AlignmentFlag.AlignCenter)
            bar.setAccessibleName(f"Download progress for {state.url}")
            self.table.setCellWidget(row, PROGRESS, bar)
        item = self.table.item(row, 0)
        title = state.title or state.url
        if item.text() != title:
            item.setText(title)
            self.table.resizeRowToContents(row)
        fetch = self.table.item(row, FETCH)
        scanned = f"{state.scanned:,} / {state.total:,}" if state.total else f"{state.scanned:,}"
        fetch.setText(f"{state.status} · {scanned} scanned")
        fetch.setToolTip(state.error or fetch.text())
        color = {"Fetching": "#7eddf1", "Finished": "#87e3af", "Failed": "#ff9fa9"}.get(state.status, "#b3bfd3")
        fetch.setForeground(QColor(color))
        self.source_updated.emit()

    def update_downloads(self, videos):
        videos = list(videos)
        self.download_all.setEnabled(any(video.sources and video.status not in DOWNLOAD_UNAVAILABLE for video in videos))
        profiles = {}
        for video in videos:
            for source in video.sources:
                profiles.setdefault(source, []).append(video)
        overall = download_stats(videos)
        self.totals.setText(f"{len(self.rows):,} profiles and links · {overall.videos:,} unique videos · "
                            f"{overall.saved:,}/{overall.queued:,} files saved · {overall.percent}% download progress")
        for source, row in self.rows.items():
            stats = download_stats(profiles.get(source, []))
            video_count = self.table.item(row, VIDEOS)
            video_count.setText(f"{stats.videos:,}")
            video_count.setToolTip(f"{stats.videos:,} unique videos listed for this source")
            files = self.table.item(row, FILES)
            files.setText(f"{stats.saved:,} / {stats.queued:,}")
            details = (f"{stats.saved:,} saved or already on disk · {stats.processed:,}/{stats.queued:,} processed"
                       f" · {stats.failed:,} failed · {stats.cancelled:,} cancelled · {stats.speed / 1_000_000:.2f} MB/s")
            bar = self.table.cellWidget(row, PROGRESS)
            bar.setValue(stats.percent)
            bar.setToolTip(details)
            files.setToolTip(details)

    def open_row(self, row, _column):
        self.view_requested.emit(self.table.item(row, 0).data(Qt.ItemDataRole.UserRole))

    def resize_rows(self, column, *_):
        if column == 0:
            self.table.resizeRowsToContents()

    def finish(self, cancelled=False, error=""):
        for url in self.batch:
            state = self.entries[url]
            if state.status not in TERMINAL:
                status = "Cancelled" if cancelled else "Failed"
                self.update_source(replace(state, status=status, error=error))
