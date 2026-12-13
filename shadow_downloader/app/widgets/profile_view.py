"""Live, modeless monitoring for a single submitted profile or playlist."""
from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QLabel, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout,
)

from ..config import profile_download_options, profile_output_folder
from ..platforms import platform_name, source_profile_name
from ..theme import STATUS_COLORS, progress_bar
from ..workers import ACTIVE, DOWNLOAD_UNAVAILABLE
from .download_stats import download_stats
from .selector import ActionSelector, ReadableSelector
from .settings_dialog import SettingsDialog
from .selection import SelectionHeader, VideoCheckDelegate


class ProfileView(QDialog):
    def __init__(self, source, workspace):
        super().__init__(workspace, Qt.WindowType.Window)
        self.source, self.workspace = source, workspace
        self.checked_keys = set()
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("Profile Monitor · Shadow")
        self.resize(880, 505)
        layout = QVBoxLayout(self)
        self.title = QLabel()
        self.title.setObjectName("profileTitle")
        self.make_readable(self.title)
        layout.addWidget(self.title)
        url = QLabel(source)
        self.make_readable(url)
        layout.addWidget(url)
        self.output_label = QLabel()
        self.make_readable(self.output_label)
        layout.addWidget(self.output_label)
        self.fetch_label = QLabel()
        self.make_readable(self.fetch_label)
        layout.addWidget(self.fetch_label)
        self.download_label = QLabel()
        self.download_label.setWordWrap(True)
        layout.addWidget(self.download_label)
        self.progress = progress_bar()
        self.progress.setAccessibleName("Profile download progress")
        layout.addWidget(self.progress)
        toolbar = QHBoxLayout()
        self.filter = ReadableSelector()
        self.filter.setAccessibleName("Filter profile videos")
        self.filter.addItems(["All Videos", "Active Downloads", "Completed", "Failed"])
        self.filter.currentTextChanged.connect(self.refresh)
        self.actions = ActionSelector("Profile Actions")
        self.actions.add_command("Open Output Folder", self.open_output)
        self.actions.add_command("Save Profile Video Links…", self.save_links)
        self.actions.add_command("Save Source Link…", self.save_source_link)
        self.actions.add_command("Retry Failed in Profile", self.retry_failed)
        toolbar.addWidget(self.filter, 1)
        toolbar.addWidget(self.actions)
        settings_button = QPushButton("Download Settings…")
        settings_button.clicked.connect(self.edit_settings)
        toolbar.addWidget(settings_button)
        self.download_button = QPushButton("Download This Profile")
        self.download_button.setObjectName("primary")
        self.download_button.clicked.connect(self.download_all)
        toolbar.addWidget(self.download_button)
        layout.addLayout(toolbar)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["", "#", "Video", "Status", "Progress", "Speed / ETA"])
        self.table.horizontalHeaderItem(0).setToolTip("Check or uncheck visible videos")
        self.selection_header = SelectionHeader(self.table)
        self.table.setHorizontalHeader(self.selection_header)
        self.table.setItemDelegateForColumn(0, VideoCheckDelegate(self.table))
        self.table.setMouseTracking(True)
        self.selection_header.toggle_requested.connect(self.toggle_visible_checks)
        self.table.itemChanged.connect(self.check_changed)
        self.table.verticalHeader().hide()
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setWordWrap(True)
        self.table.setTextElideMode(Qt.TextElideMode.ElideNone)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 38)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        for column in (1, 3, 4, 5):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.sectionResized.connect(lambda column, *_: self.table.resizeRowsToContents() if column == 2 else None)
        self.table.cellDoubleClicked.connect(self.open_video_details)
        self.visible_keys = []
        layout.addWidget(self.table, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.close)
        self.download_checked_button = buttons.addButton("Download Checked (0)", QDialogButtonBox.ButtonRole.ActionRole)
        self.download_checked_button.clicked.connect(self.download_selected)
        layout.addWidget(buttons)

    @staticmethod
    def make_readable(label):
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        label.setWordWrap(True)

    def members(self):
        return [(key, video) for key, video in self.workspace.videos.items() if self.source in video.sources]

    def refresh(self, *_):
        state = self.workspace.fetch_monitor.entries.get(self.source)
        title = (state.title or self.source) if state else self.source
        self.title.setText(title)
        settings = self.workspace.app_settings
        options = profile_download_options(settings, self.source)
        custom = settings.profiles.get(self.source)
        scope = "Profile overrides" if custom else "Default settings"
        self.output_label.setText(f"{scope} · {options.quality}\nOutput: {self.output_folder(options)}")
        if state:
            scanned = f"{state.scanned:,}" + (f" / {state.total:,}" if state.total else "")
            self.fetch_label.setText(f"Fetch: {state.status} · {scanned} scanned · {state.found:,} found"
                                     + (f" · {state.error}" if state.error else ""))
        members = self.members()
        videos = [video for _, video in members]
        stats = download_stats(videos)
        self.progress.setValue(stats.percent)
        self.progress.setFormat("%v / %m (%p%)")
        self.download_label.setText(f"{stats.videos:,} videos · {stats.saved:,}/{stats.queued:,} files saved"
                                    f" · {stats.failed:,} failed · {stats.cancelled:,} cancelled"
                                    f" · {stats.speed / 1_000_000:.2f} MB/s")
        self.download_button.setEnabled(any(video.status not in DOWNLOAD_UNAVAILABLE for video in videos))
        self.actions.set_command_enabled("Retry Failed in Profile", bool(stats.failed))
        mode = self.filter.currentText()
        visible = [(key, video) for key, video in members if mode == "All Videos"
                   or (mode == "Active Downloads" and video.status in ACTIVE) or video.status == mode]
        self.visible_keys = [key for key, _ in visible]
        numbers = {key: number for number, (key, _) in enumerate(members, 1)}
        self.checked_keys.intersection_update(numbers)
        with QSignalBlocker(self.table):
            self.render_rows(visible, numbers)
        self.table.resizeRowsToContents()
        self.update_selection()
        self.actions.set_command_enabled("Save Profile Video Links…", bool(members))

    def render_rows(self, visible, numbers):
        self.table.setRowCount(len(visible))
        for row, (key, video) in enumerate(visible):
            check = self.table.item(row, 0)
            if check is None:
                check = QTableWidgetItem()
                check.setFlags(check.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                self.table.setItem(row, 0, check)
            check.setData(Qt.ItemDataRole.UserRole, key)
            check.setCheckState(Qt.CheckState.Checked if key in self.checked_keys else Qt.CheckState.Unchecked)
            rate = f"{video.speed / 1_000_000:.2f} MB/s" if video.speed else "—"
            if video.eta is not None:
                rate += f" · {int(video.eta)} s"
            for column, value in enumerate((str(numbers[key]), video.title, video.status, f"{video.progress}%", rate), 1):
                item = self.table.item(row, column)
                if item is None:
                    item = QTableWidgetItem()
                    if column != 2:
                        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    self.table.setItem(row, column, item)
                if item.text() != value:
                    item.setText(value)
                if column == 3:
                    item.setForeground(QColor(STATUS_COLORS.get(video.status, "#edf0f7")))
                    item.setToolTip(video.error or video.status)

    def check_changed(self, item):
        if item.column() != 0:
            return
        key = item.data(Qt.ItemDataRole.UserRole)
        if item.checkState() == Qt.CheckState.Checked:
            self.checked_keys.add(key)
        else:
            self.checked_keys.discard(key)
        self.update_selection()

    def toggle_visible_checks(self):
        visible = set(self.visible_keys)
        if visible.issubset(self.checked_keys):
            self.checked_keys.difference_update(visible)
        else:
            self.checked_keys.update(visible)
        self.refresh()

    def update_selection(self):
        count = len(self.checked_keys.intersection(self.visible_keys))
        state = Qt.CheckState.Unchecked
        if count:
            state = Qt.CheckState.Checked if count == len(self.visible_keys) else Qt.CheckState.PartiallyChecked
        self.selection_header.update_selection(state, bool(self.visible_keys))
        checked = len(self.checked_keys)
        self.download_checked_button.setText(f"Download Checked ({checked:,})")
        self.download_checked_button.setEnabled(bool(checked))

    def download_selected(self):
        keys = [key for key, _ in self.members() if key in self.checked_keys]
        self.workspace.profile_download_requested.emit(self.workspace, keys, self.source)

    def edit_settings(self):
        dialog = SettingsDialog(self.workspace.app_settings, self, source=self.source)
        if dialog.exec():
            self.workspace.profile_settings_changed.emit()
            self.refresh()

    def output_folder(self, options):
        state = self.workspace.fetch_monitor.entries.get(self.source)
        name = source_profile_name(self.source, state.title if state else "")
        try:
            return profile_output_folder(options, platform_name("", self.source), name)
        except (ValueError, OSError, RuntimeError):
            return options.root

    def open_output(self):
        options = profile_download_options(self.workspace.app_settings, self.source)
        self.workspace.open_output_requested.emit(str(self.output_folder(options)))

    def save_links(self):
        links = [video.url for _, video in self.members()]
        name = "Profile video links"
        if links:
            self.workspace.show_link_export({name: links}, {name: {self.source: links}}, self)

    def save_source_link(self):
        name = "Source profile link"
        links = [self.source]
        self.workspace.show_link_export({name: links}, {name: {self.source: links}}, self)

    def open_video_details(self, row, column):
        if column != 0:
            self.workspace.show_details(self.visible_keys[row], parent=self)

    def download_all(self):
        self.workspace.profile_download_requested.emit(self.workspace, [key for key, _ in self.members()], self.source)

    def retry_failed(self):
        self.workspace.profile_download_requested.emit(
            self.workspace, [key for key, video in self.members() if video.status == "Failed"], self.source)
