"""Browse detected website links and submit a chosen batch to Shadow."""
from PySide6.QtCore import QThreadPool, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from ..workers import clipboard_links, export_links
from ..website_preview import WebsitePreviewWorker
from .selector import ReadableSelector


class WebsitePreviewDialog(QDialog):
    fetch_requested = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent, Qt.WindowType.Window)
        self.setWindowTitle("Website Preview · Shadow")
        self.resize(1000, 590)
        self.worker = None
        self.links = ()
        self.checked = set()
        layout = QVBoxLayout(self)
        input_row = QHBoxLayout()
        self.address = QLineEdit()
        self.address.setPlaceholderText("Paste a homepage, episode, or media URL")
        self.address.setAccessibleName("Website address")
        self.address.returnPressed.connect(self.scan)
        input_row.addWidget(self.address, 1)
        paste = QPushButton("Paste")
        paste.clicked.connect(self.paste_url)
        input_row.addWidget(paste)
        self.scan_button = QPushButton("Preview Website")
        self.scan_button.setObjectName("primary")
        self.scan_button.clicked.connect(self.scan)
        input_row.addWidget(self.scan_button)
        layout.addLayout(input_row)
        self.status = QLabel("Enter a website address to see its links.")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.status)
        toolbar = QHBoxLayout()
        self.filter = ReadableSelector()
        self.filter.setAccessibleName("Website link type")
        self.filter.addItems(["All Links", "Media", "Embed", "Page"])
        toolbar.addWidget(self.filter)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search titles or URLs")
        toolbar.addWidget(self.search, 1)
        self.select_listed = QPushButton("Select Listed")
        self.select_listed.clicked.connect(self.toggle_listed)
        toolbar.addWidget(self.select_listed)
        layout.addLayout(toolbar)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Select", "Type", "Title", "URL"])
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(True)
        self.table.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.table.verticalHeader().hide()
        header = self.table.horizontalHeader()
        for column in (0, 1):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        for column in (2, 3):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        header.sectionResized.connect(lambda *_: self.table.resizeRowsToContents())
        self.table.cellDoubleClicked.connect(lambda row, _: self.scan_row(row))
        self.table.currentCellChanged.connect(lambda *_: self.update_buttons())
        self.table.itemChanged.connect(self.check_changed)
        layout.addWidget(self.table, 1)
        footer = QHBoxLayout()
        self.preview_page = QPushButton("Preview Highlighted Page")
        self.preview_page.clicked.connect(lambda: self.scan_row(self.table.currentRow()))
        footer.addWidget(self.preview_page)
        self.browser = QPushButton("Open in Browser")
        self.browser.clicked.connect(self.open_browser)
        footer.addWidget(self.browser)
        self.selection_label = QLabel()
        footer.addWidget(self.selection_label)
        footer.addStretch()
        self.save = QPushButton("Save Selected Links…")
        self.save.clicked.connect(self.save_links)
        footer.addWidget(self.save)
        self.fetch = QPushButton("Fetch Selected in Shadow")
        self.fetch.setObjectName("primary")
        self.fetch.clicked.connect(self.submit)
        footer.addWidget(self.fetch)
        layout.addLayout(footer)
        self.filter.currentTextChanged.connect(self.render)
        self.search.textChanged.connect(self.render)
        self.update_buttons()

    def paste_url(self):
        links = clipboard_links(QApplication.clipboard().text())
        if links:
            self.address.setText(links[0])
        else:
            self.status.setText("Copy an HTTP or HTTPS URL first.")

    def scan(self):
        if self.worker is not None:
            return
        self.worker = WebsitePreviewWorker(self.address.text().strip())
        self.worker.events.result.connect(self.receive, Qt.ConnectionType.QueuedConnection)
        self.worker.events.done.connect(self.scan_done, Qt.ConnectionType.QueuedConnection)
        self.status.setText("Loading the website…")
        self.scan_button.setEnabled(False)
        self.update_buttons()
        QThreadPool.globalInstance().start(self.worker)

    def receive(self, status, preview, error):
        if status != "Finished":
            self.status.setText(error or "Website preview was cancelled.")
            return
        self.address.setText(preview.url)
        self.links = preview.links
        self.checked.clear()
        counts = {kind: sum(link.kind == kind for link in self.links) for kind in ("Media", "Embed", "Page")}
        self.status.setText(f"{preview.title}\n{counts['Media']} media · {counts['Embed']} embeds · {counts['Page']} pages"
                            + ("" if self.links else " · No links found in the page HTML"))
        self.filter.setCurrentText("All Links")
        self.search.clear()
        self.render()

    def scan_done(self):
        self.worker = None
        self.scan_button.setEnabled(True)
        self.update_buttons()

    def listed(self):
        kind = self.filter.currentText()
        query = self.search.text().strip().casefold()
        return [link for link in self.links if (kind == "All Links" or link.kind == kind)
                and query in f"{link.title} {link.url}".casefold()]

    def render(self, *_):
        links = self.listed()
        self.table.blockSignals(True)
        try:
            self.table.setRowCount(len(links))
            for row, link in enumerate(links):
                check = QTableWidgetItem()
                check.setData(Qt.ItemDataRole.UserRole, link.url)
                check.setCheckState(Qt.CheckState.Checked if link.url in self.checked else Qt.CheckState.Unchecked)
                self.table.setItem(row, 0, check)
                for column, value in enumerate((link.kind, link.title, link.url), 1):
                    item = QTableWidgetItem(value)
                    item.setToolTip(value)
                    self.table.setItem(row, column, item)
            self.table.resizeRowsToContents()
        finally:
            self.table.blockSignals(False)
        self.update_buttons()

    def check_changed(self, item):
        if item.column() == 0:
            url = item.data(Qt.ItemDataRole.UserRole)
            if item.checkState() == Qt.CheckState.Checked:
                self.checked.add(url)
            else:
                self.checked.discard(url)
            self.update_buttons()

    def toggle_listed(self):
        listed = {link.url for link in self.listed()}
        if listed.issubset(self.checked):
            self.checked.difference_update(listed)
        else:
            self.checked.update(listed)
        self.render()

    def update_buttons(self):
        row = self.table.currentRow()
        highlighted = row >= 0 and self.table.item(row, 3) is not None
        listed = {link.url for link in self.listed()}
        self.select_listed.setEnabled(bool(listed))
        self.select_listed.setText("Deselect Listed" if listed and listed.issubset(self.checked) else "Select Listed")
        self.preview_page.setEnabled(highlighted and self.worker is None)
        self.browser.setEnabled(highlighted)
        self.save.setEnabled(bool(self.checked))
        self.fetch.setEnabled(bool(self.checked))
        self.selection_label.setText(f"{len(self.checked):,} selected")

    def scan_row(self, row):
        item = self.table.item(row, 3) if row >= 0 else None
        if item and self.worker is None:
            self.address.setText(item.text())
            self.scan()

    def open_browser(self):
        item = self.table.item(self.table.currentRow(), 3)
        if item:
            QDesktopServices.openUrl(QUrl(item.text()))

    def selected_urls(self):
        return [link.url for link in self.links if link.url in self.checked]

    def submit(self):
        urls = self.selected_urls()
        if urls:
            self.fetch_requested.emit(urls)

    def save_links(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save website links", "website-links.txt", "Text files (*.txt)")
        if path:
            if not path.lower().endswith(".txt"):
                path += ".txt"
            try:
                export_links(path, self.selected_urls())
                self.status.setText(f"Saved selected links to {path}")
            except OSError as error:
                self.status.setText(str(error))
