"""A platform workspace with its own list, filters and queue controls."""
from datetime import date, timedelta
from html import escape
from pathlib import Path

from PySide6.QtCore import QDate, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDateEdit, QDialog, QFileDialog,
    QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu, QPlainTextEdit, QPushButton, QTableWidget,
    QTableWidgetItem, QToolButton, QVBoxLayout, QWidget,
)

from ..platforms import MIXED_PLATFORMS, platform_name
from ..theme import STATUS_COLORS, progress_bar
from ..workers import ACTIVE, QUALITIES, export_links, import_links, parse_links, valid_url

ROLE = Qt.ItemDataRole.UserRole


class SortItem(QTableWidgetItem):
    def __lt__(self, other):
        left, right = self.data(ROLE + 1), other.data(ROLE + 1)
        return left < right if left is not None and right is not None else super().__lt__(other)


def button(label, callback, primary=False):
    item = QPushButton(label)
    item.clicked.connect(lambda: callback())
    if primary:
        item.setObjectName("primary")
    return item


class VideoTable(QTableWidget):
    remove_requested = Signal()
    viewport_resized = Signal()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.viewport_resized.emit()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.remove_requested.emit()
            event.accept()
        else:
            super().keyPressEvent(event)


class PlatformTab(QWidget):
    fetch_requested = Signal(object, object, object, object)
    download_requested = Signal(object, object)
    cancel_requested = Signal(object)
    pause_requested = Signal(object, bool)
    log = Signal(str)

    def __init__(self, platform, preferences=None, parent=None):
        super().__init__(parent)
        self.platform = platform
        self.videos = {}
        self.next_key = 0
        self.anchor = None
        self.rendering = False
        self.paused = False
        self.fetching = False
        self.thumbnails = {}
        self.thumbnail_pending = {}
        self.thumbnail_attempted = set()
        self.thumbnail_waiting = []
        self.show_thumbnails = True
        self.network = QNetworkAccessManager(self)
        self.network.finished.connect(self.thumbnail_finished)
        self.build()
        preferences = preferences if isinstance(preferences, dict) else {}
        self.clean.setChecked(preferences.get("clean") is not False)
        quality = preferences.get("quality")
        if quality in QUALITIES:
            self.quality.setCurrentText(quality)
        if isinstance(preferences.get("url"), str):
            self.url.setPlainText(preferences["url"])
        for field, key in ((self.from_date, "from_date"), (self.to_date, "to_date")):
            value = preferences.get(key)
            if isinstance(value, str):
                saved = QDate.fromString(value, "yyyy-MM-dd")
                if saved.isValid():
                    field.setDate(saved)
        self.date_enabled.setChecked(preferences.get("date_enabled") is True)
        self.options_button.setChecked(self.date_enabled.isChecked())

    def build(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 10, 0, 0)
        card = QFrame()
        card.setObjectName("card")
        form = QVBoxLayout(card)
        url_bar = QHBoxLayout()
        self.url = QPlainTextEdit()
        self.url.setPlaceholderText("Paste profile, channel, playlist, or video URLs, one per line")
        self.url.setAccessibleName("Profile and video links")
        self.url.setTabChangesFocus(True)
        self.url.setMaximumHeight(85)
        self.url.setMinimumHeight(65)
        self.url.textChanged.connect(self.update_link_count)
        form.addWidget(self.url)
        self.link_count = QLabel("0 links")
        url_bar.addWidget(self.link_count, 1)
        self.fetch_button = button("Fetch Links", self.fetch_url, True)
        url_bar.addWidget(self.fetch_button)
        url_bar.addWidget(button("Import .txt", self.import_dialog))
        url_bar.addWidget(button("Export .txt", self.export_dialog))
        self.options_button = QToolButton()
        self.options_button.setText("Date && Quality")
        self.options_button.setCheckable(True)
        self.options_button.setToolTip("Show date filters and download quality.")
        url_bar.addWidget(self.options_button)
        form.addLayout(url_bar)
        options_panel = QWidget()
        options_layout = QVBoxLayout(options_panel)
        options_layout.setContentsMargins(0, 0, 0, 0)
        options_panel.hide()
        self.options_button.toggled.connect(options_panel.setVisible)
        form.addWidget(options_panel)
        filters = QHBoxLayout()
        self.date_enabled = QCheckBox("Filter by Date Range")
        self.from_date = self.date_picker(date.today() - timedelta(days=29))
        self.to_date = self.date_picker(date.today())
        self.preset = QComboBox()
        self.preset.addItems(["Date Presets", "All Time", "Last 7 Days", "Last 30 Days", "This Year"])
        self.preset.currentTextChanged.connect(self.apply_preset)
        for widget in (self.date_enabled, QLabel("From"), self.from_date, QLabel("To"), self.to_date, self.preset):
            filters.addWidget(widget)
        filters.addStretch()
        self.clean = QCheckBox("Prefer Clean / No-Watermark Source")
        self.clean.setToolTip("Prefer MP4 and native clean streams where available. Public sources may contain a baked-in watermark.")
        self.quality = QComboBox()
        self.quality.addItems(QUALITIES)
        options_layout.addLayout(filters)
        quality_row = QHBoxLayout()
        quality_row.addWidget(self.clean)
        quality_row.addStretch()
        quality_row.addWidget(QLabel("Download quality"))
        quality_row.addWidget(self.quality)
        options_layout.addLayout(quality_row)
        layout.addWidget(card)
        self.date_enabled.toggled.connect(self.update_dates)
        self.from_date.dateChanged.connect(self.apply_filters)
        self.to_date.dateChanged.connect(self.apply_filters)
        tools = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search titles, creators, or URLs")
        self.search.textChanged.connect(self.apply_filters)
        self.status_filter = QComboBox()
        self.status_filter.addItems(["All", "Selected", "Downloading", "Completed", "Failed"])
        self.status_filter.currentTextChanged.connect(self.apply_filters)
        tools.addWidget(self.search, 1)
        tools.addWidget(self.status_filter)
        self.platform_filter = QComboBox()
        self.platform_filter.addItem("Any source")
        self.platform_filter.setAccessibleName("Filter results by source platform")
        self.platform_filter.setVisible(self.platform in MIXED_PLATFORMS)
        self.platform_filter.currentTextChanged.connect(self.apply_filters)
        tools.addWidget(self.platform_filter)
        self.selection_button = button("Select Listed", self.toggle_list_selection)
        self.selection_button.setToolTip("Check or uncheck every visible video.")
        tools.addWidget(self.selection_button)
        manage = QToolButton()
        manage.setText("List Actions")
        manage.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        list_menu = QMenu(manage)
        list_menu.addAction("Remove Selected", self.remove_selected)
        list_menu.addAction("Remove Unchecked", lambda: self.remove_keys(k for k, v in self.videos.items() if not v.checked))
        list_menu.addAction("Clear List", lambda: self.remove_keys(self.videos))
        manage.setMenu(list_menu)
        tools.addWidget(manage)
        layout.addLayout(tools)
        self.table = VideoTable(0, 9)
        self.table.setHorizontalHeaderLabels(["☑", "#", "Video Title", "Upload Date", "Length / Quality", "Views",
                                             "Status", "Progress", "Actions"])
        self.table.horizontalHeaderItem(0).setToolTip("Select or deselect all visible videos")
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(True)
        self.table.setShowGrid(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setIconSize(self.table.iconSize().expandedTo(self.size_hint_thumb()))
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(38)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        header.setSectionResizeMode(7, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(7, 155)
        self.table.setSortingEnabled(True)
        self.table.sortItems(1, Qt.SortOrder.AscendingOrder)
        header.sectionClicked.connect(self.header_clicked)
        self.table.itemChanged.connect(self.check_changed)
        self.table.remove_requested.connect(self.remove_selected)
        self.table.cellDoubleClicked.connect(lambda row, column: self.show_details(self.row_key(row)) if column == 2 else None)
        self.row_resize = QTimer(self)
        self.row_resize.setSingleShot(True)
        self.row_resize.setInterval(125)
        self.row_resize.timeout.connect(self.resize_video_rows)
        self.table.viewport_resized.connect(self.row_resize.start)
        header.sectionResized.connect(lambda *_: self.row_resize.start())
        layout.addWidget(self.table, 1)
        actions = QHBoxLayout()
        actions.addWidget(button("Download Selected", lambda: self.request_download(checked=True), True))
        actions.addWidget(button("Download All (Listed)", self.request_download))
        self.pause_button = button("Pause", self.toggle_pause)
        actions.addWidget(self.pause_button)
        actions.addWidget(button("Cancel All", lambda: self.cancel_requested.emit(self)))
        actions.addWidget(button("Retry Failed", lambda: self.request_download(failed=True)))
        actions.addStretch()
        self.count = QLabel()
        actions.addWidget(self.count)
        layout.addLayout(actions)
        self.update_dates()

    @staticmethod
    def size_hint_thumb():
        from PySide6.QtCore import QSize
        return QSize(52, 30)

    @staticmethod
    def date_picker(value):
        widget = QDateEdit(QDate(value.year, value.month, value.day))
        widget.setDisplayFormat("yyyy-MM-dd")
        widget.setCalendarPopup(True)
        return widget

    def update_dates(self):
        for widget in (self.from_date, self.to_date):
            widget.setEnabled(self.date_enabled.isChecked())
        self.apply_filters()

    def apply_preset(self, preset):
        if preset == "Date Presets":
            return
        today = date.today()
        starts = {"Last 7 Days": today - timedelta(days=6), "Last 30 Days": today - timedelta(days=29),
                  "This Year": today.replace(month=1, day=1)}
        if preset in starts:
            start = starts[preset]
            self.from_date.setDate(QDate(start.year, start.month, start.day))
            self.to_date.setDate(QDate.currentDate())
        self.date_enabled.setChecked(preset in starts)

    def date_bounds(self):
        if self.date_enabled.isChecked():
            return self.from_date.date().toPython(), self.to_date.date().toPython()
        return None, None

    def fetch_url(self):
        self.fetch(parse_links(self.url.toPlainText()))

    def resize_video_rows(self):
        header = self.table.horizontalHeader()
        other_width = sum(header.sectionSize(column) for column in range(self.table.columnCount()) if column != 2)
        title_width = max(260, self.table.viewport().width() - other_width)
        if header.sectionSize(2) != title_width:
            header.resizeSection(2, title_width)
        self.table.resizeRowsToContents()

    def update_link_count(self):
        links = parse_links(self.url.toPlainText())
        self.link_count.setText(f"{len(links):,} link{'s' if len(links) != 1 else ''}")

    def apply_display(self, settings):
        self.show_thumbnails = settings.show_thumbnails
        self.table.setWordWrap(settings.wrap_titles)
        self.table.setTextElideMode(Qt.TextElideMode.ElideNone if settings.wrap_titles else Qt.TextElideMode.ElideRight)
        for row in range(self.table.rowCount()):
            url = self.videos[self.row_key(row)].thumbnail
            self.table.item(row, 2).setIcon(self.thumbnails.get(url, QIcon()) if self.show_thumbnails else QIcon())
            self.load_thumbnail(url)
        self.row_resize.start()

    def show_details(self, key):
        video = self.videos[key]
        details = QDialog(self)
        details.setWindowTitle("Video Details")
        details.resize(680, 340)
        layout = QVBoxLayout(details)
        content = QPlainTextEdit()
        content.setReadOnly(True)
        content.setPlainText(
            f"{video.title}\n\nPlatform: {platform_name(video.extractor, video.url)}\n"
            f"Creator: {video.creator or '—'}\nUpload date: {video.uploaded or '—'}\n"
            f"Status: {video.status}\n\n{video.url}"
            + (f"\n\n{video.error}" if video.error else "")
            + (f"\n\nSaved file: {video.path}" if video.path else "")
        )
        layout.addWidget(content)
        layout.addWidget(button("Copy Link", lambda: QApplication.clipboard().setText(video.url)))
        details.exec()

    def fetch(self, urls):
        start, end = self.date_bounds()
        if start and start > end:
            self.log.emit("From Date must be on or before To Date.")
        elif not any(valid_url(url) for url in urls):
            self.log.emit("Enter at least one valid HTTP(S) URL.")
        else:
            self.fetch_requested.emit(self, urls, start, end)

    def import_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import links", "", "Text files (*.txt)")
        if path:
            try:
                links = list(dict.fromkeys(parse_links(self.url.toPlainText()) + import_links(path)))
                self.url.setPlainText("\n".join(links))
                self.fetch(links)
            except (OSError, UnicodeError) as error:
                self.log.emit(str(error))

    def export_dialog(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export links", "shadow-links.txt", "Text files (*.txt)")
        if path:
            try:
                visible = self.visible_keys()
                chosen = [key for key in visible if self.videos[key].checked] or visible
                export_links(Path(path), (self.videos[key].url for key in chosen))
                self.log.emit(f"Exported {len(chosen)} listing(s) to {path}")
            except OSError as error:
                self.log.emit(str(error))

    def add_video(self, video):
        if any(other.url == video.url or (video.id and video.extractor and
                                          (other.extractor.lower(), other.id) == (video.extractor.lower(), video.id))
               for other in self.videos.values()):
            return
        key = self.next_key
        self.next_key += 1
        self.videos[key] = video
        platform = platform_name(video.extractor, video.url)
        if self.platform in MIXED_PLATFORMS and self.platform_filter.findText(platform) < 0:
            self.platform_filter.addItem(platform)
        self.insert_row(key)
        self.apply_filters()
        self.load_thumbnail(video.thumbnail)

    def load_thumbnail(self, url):
        if not self.show_thumbnails:
            return
        if valid_url(url) and url not in self.thumbnail_attempted:
            self.thumbnail_attempted.add(url)
            self.thumbnail_waiting.append(url)
        while self.thumbnail_waiting and len(self.thumbnail_pending) < 8:
            url = self.thumbnail_waiting.pop(0)
            request = QNetworkRequest(QUrl(url))
            request.setTransferTimeout(8000)
            reply = self.network.get(request)
            self.thumbnail_pending[reply] = url
            reply.downloadProgress.connect(lambda count, total: reply.abort() if max(count, total) > 2_000_000 else None)

    def thumbnail_finished(self, reply):
        url = self.thumbnail_pending.pop(reply, "")
        if reply.error().value == 0:
            pixmap = QPixmap()
            if pixmap.loadFromData(reply.readAll()):
                icon = QIcon(pixmap.scaled(self.size_hint_thumb(), Qt.AspectRatioMode.KeepAspectRatio,
                                           Qt.TransformationMode.SmoothTransformation))
                self.thumbnails[url] = icon
                for row in range(self.table.rowCount()):
                    if self.show_thumbnails and self.videos[self.row_key(row)].thumbnail == url:
                        self.table.item(row, 2).setIcon(icon)
        reply.deleteLater()
        self.load_thumbnail("")

    def insert_row(self, key):
        video = self.videos[key]
        self.rendering = True
        self.table.setSortingEnabled(False)
        row = self.table.rowCount()
        self.table.insertRow(row)
        checkbox = QTableWidgetItem()
        checkbox.setData(ROLE, key)
        checkbox.setFlags(checkbox.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        checkbox.setCheckState(Qt.CheckState.Checked if video.checked else Qt.CheckState.Unchecked)
        self.table.setItem(row, 0, checkbox)
        title = QTableWidgetItem(video.title)
        title.setToolTip("<br>".join(escape(text) for text in (video.title, video.creator, video.url)))
        if self.show_thumbnails and video.thumbnail in self.thumbnails:
            title.setIcon(self.thumbnails[video.thumbnail])
        self.table.setItem(row, 2, title)
        duration = int(video.duration or 0)
        time = f"{duration // 3600}:{duration // 60 % 60:02d}:{duration % 60:02d}" if duration else "—"
        for col, label, sort_value in (
            (1, str(row + 1), row + 1), (3, str(video.uploaded or "—"), video.uploaded.toordinal() if video.uploaded else 0),
            (4, f"{time}  ·  {video.resolution or '—'}", duration),
            (5, f"{video.views:,}" if video.views is not None else "—", video.views if video.views is not None else -1),
            (6, video.status, video.status),
        ):
            item = SortItem(label)
            item.setData(ROLE + 1, sort_value)
            self.table.setItem(row, col, item)
        progress_cell = QWidget()
        progress_layout = QVBoxLayout(progress_cell)
        progress_layout.setContentsMargins(4, 4, 4, 4)
        progress_layout.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        bar = progress_bar()
        bar.setMaximumHeight(24)
        progress_layout.addWidget(bar)
        self.table.setCellWidget(row, 7, progress_cell)
        container = QWidget()
        actions = QHBoxLayout(container)
        actions.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        actions.setContentsMargins(4, 0, 4, 0)
        menu_button = QToolButton()
        menu_button.setText("Actions")
        menu_button.setAccessibleName(f"Actions for {video.title}")
        menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(menu_button)
        menu.addAction("Video Details", lambda: self.show_details(key))
        menu.addAction("Copy Link", lambda: QApplication.clipboard().setText(video.url))
        menu.addAction("Open File", lambda: self.open_file(key))
        menu.addAction("Retry", lambda: self.download_requested.emit(self, [key]))
        menu.addAction("Remove", lambda: self.remove_keys([key]))
        menu_button.setMenu(menu)
        actions.addWidget(menu_button)
        self.table.setCellWidget(row, 8, container)
        self.update_row(key)
        self.table.setSortingEnabled(True)
        self.row_resize.start()
        self.rendering = False

    def row_key(self, row):
        return self.table.item(row, 0).data(ROLE)

    def visible_keys(self):
        return [self.row_key(row) for row in range(self.table.rowCount()) if not self.table.isRowHidden(row)]

    def update_row(self, key):
        video = self.videos[key]
        row = next((i for i in range(self.table.rowCount()) if self.row_key(i) == key), None)
        if row is None:
            return
        status = self.table.item(row, 6)
        bar = self.table.cellWidget(row, 7).layout().itemAt(0).widget()
        controls = self.table.cellWidget(row, 8).findChild(QToolButton).menu().actions()
        status.setForeground(QColor(STATUS_COLORS.get(video.status, "#edf0f7")))
        status.setToolTip(video.error or video.status)
        status.setText(video.status)
        status.setData(ROLE + 1, video.status)
        bar.setValue(video.progress)
        rate = f" · {video.speed / 1_000_000:.2f} MB/s" if video.speed else ""
        eta = f" · ETA {int(video.eta)}s" if video.eta is not None else ""
        bar.setFormat(f"%p%{rate}{eta}")
        bar.setToolTip(bar.text())
        controls[2].setEnabled(video.path is not None)
        controls[3].setEnabled(video.status in {"Failed", "Cancelled"})
        controls[4].setEnabled(video.status not in ACTIVE)
        if not self.rendering:
            self.apply_filters()

    def open_file(self, key):
        path = self.videos[key].path
        if path and path.is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        else:
            self.log.emit("The downloaded file is no longer available.")

    def apply_filters(self, *_):
        start, end = self.date_bounds()
        query = self.search.text().strip().casefold()
        selected = self.status_filter.currentText()
        platform = self.platform_filter.currentIndex()
        count = 0
        for row in range(self.table.rowCount()):
            video = self.videos[self.row_key(row)]
            matches_date = not start or bool(video.uploaded and start <= video.uploaded <= end)
            matches_status = (selected == "All" or (selected == "Selected" and video.checked)
                              or (selected == "Downloading" and video.status in {"Downloading", "Merging"})
                              or video.status == selected)
            name = platform_name(video.extractor, video.url)
            matches_platform = platform == 0 or self.platform_filter.currentText() == name
            match = (matches_date and matches_status and matches_platform and
                     query in f"{video.title} {video.creator} {video.url} {name}".casefold())
            self.table.setRowHidden(row, not match)
            count += bool(match)
        self.count.setText(f"{count:,} listed / {len(self.videos):,} total")
        visible = self.visible_keys()
        self.selection_button.setEnabled(bool(visible))
        self.selection_button.setText(
            "Deselect Listed" if visible and all(self.videos[key].checked for key in visible) else "Select Listed"
        )

    def check_changed(self, item):
        if self.rendering or item.column() != 0:
            return
        key = item.data(ROLE)
        checked = item.checkState() == Qt.CheckState.Checked
        visible = self.visible_keys()
        keys = [key]
        if QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier and self.anchor in visible and key in visible:
            left, right = sorted((visible.index(self.anchor), visible.index(key)))
            keys = visible[left:right + 1]
        self.anchor = key
        self.set_checked(keys, checked)

    def header_clicked(self, column):
        if column == 0:
            self.toggle_list_selection()

    def toggle_list_selection(self):
        keys = self.visible_keys()
        self.set_checked(keys, not all(self.videos[key].checked for key in keys))

    def set_checked(self, keys, checked):
        keys = set(keys)
        self.rendering = True
        for row in range(self.table.rowCount()):
            key = self.row_key(row)
            if key in keys:
                self.videos[key].checked = checked
                self.table.item(row, 0).setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        self.rendering = False
        self.apply_filters()

    def remove_selected(self):
        highlighted = {self.row_key(index.row()) for index in self.table.selectionModel().selectedRows()
                       if not self.table.isRowHidden(index.row())}
        self.remove_keys(highlighted or [key for key in self.visible_keys() if self.videos[key].checked])

    def remove_keys(self, keys):
        keys = set(keys)
        self.table.setSortingEnabled(False)
        for row in reversed(range(self.table.rowCount())):
            key = self.row_key(row)
            if key in keys and self.videos[key].status not in ACTIVE:
                self.table.removeRow(row)
                del self.videos[key]
        indices = {key: index for index, key in enumerate(self.videos, 1)}
        for row in range(self.table.rowCount()):
            index = indices[self.row_key(row)]
            item = self.table.item(row, 1)
            item.setText(str(index))
            item.setData(ROLE + 1, index)
        self.table.setSortingEnabled(True)
        self.apply_filters()

    def request_download(self, *, checked=False, failed=False):
        keys = [key for key in self.visible_keys() if (not checked or self.videos[key].checked)
                and (not failed or self.videos[key].status == "Failed")]
        self.download_requested.emit(self, keys)

    def toggle_pause(self):
        self.paused = not self.paused
        self.pause_button.setText("Resume" if self.paused else "Pause")
        self.pause_requested.emit(self, self.paused)
