import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QAbstractItemView, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QStyledItemDelegate, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..fonts import subtitle_fonts
from ..languages import DEFAULT_PAIR, language_name
from ..srt_utils import edited_cue, format_time, read_srt
from ..theme import button, muted


class MultilineDelegate(QStyledItemDelegate):
    def createEditor(self, parent, _option, _index):
        editor = QPlainTextEdit(parent)
        editor.setTabChangesFocus(True)
        editor.setFont(_index.data(Qt.ItemDataRole.FontRole) or editor.font())
        return editor

    def setEditorData(self, editor, index):
        editor.setPlainText(index.data(Qt.ItemDataRole.EditRole) or "")

    def setModelData(self, editor, model, index):
        model.setData(index, editor.toPlainText(), Qt.ItemDataRole.EditRole)


class SubtitleEditor(QWidget):
    save_requested = Signal(object, object, bool)

    def __init__(self):
        super().__init__()
        self.job = None
        self.original = []
        self.dirty = False
        self.loading = False
        layout = QVBoxLayout(self)
        toolbar = QHBoxLayout()
        self.name = muted("A translated file will appear here when you open it for review.")
        toolbar.addWidget(self.name, 1)
        self.save = button("Save Edits", lambda: self.submit(False))
        self.render = button("Re-Render Video with Edited Subtitles", lambda: self.submit(True), True)
        self.import_srt = button("Import Translated SRT", self.import_translation)
        self.repair_flagged = QPushButton("Retranslate Flagged Cues")
        self.repair_flagged.hide()
        self.repair_enabled = False
        toolbar.addWidget(self.repair_flagged)
        toolbar.addWidget(self.import_srt)
        toolbar.addWidget(self.save)
        toolbar.addWidget(self.render)
        layout.addLayout(toolbar)
        search_bar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Find text or a timecode")
        self.search.setAccessibleName("Search subtitles")
        self.search.textChanged.connect(self.filter_cues)
        search_bar.addWidget(self.search, 1)
        self.cue_count = muted()
        self.cue_count.setMinimumWidth(self.cue_count.fontMetrics().horizontalAdvance("999,999 / 999,999 cues") + 12)
        search_bar.addWidget(self.cue_count)
        layout.addLayout(search_bar)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["#", "Start Time", "End Time", "Source Text", "Translated Text"])
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(62)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        for column in (3, 4):
            self.table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
            self.table.setItemDelegateForColumn(column, MultilineDelegate(self.table))
        self.table.setWordWrap(True)
        self.table.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.table.itemChanged.connect(self.changed)
        self.table.currentCellChanged.connect(lambda *_: self.preview_cue())
        layout.addWidget(self.table, 1)
        self.preview = QLabel()
        self.preview.setObjectName("cuePreview")
        self.preview.setTextFormat(Qt.TextFormat.PlainText)
        self.preview.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setWordWrap(True)
        layout.addWidget(self.preview)
        self.error = muted()
        layout.addWidget(self.error)
        self.set_available(False)

    def enable_flagged_repair(self, callback):
        self.repair_enabled = True
        self.repair_flagged.clicked.connect(callback)

    def set_available(self, available):
        self.import_srt.setEnabled(available)
        self.repair_flagged.setEnabled(available)
        self.save.setEnabled(available)
        self.render.setEnabled(available)
        self.table.setEnabled(available)
        self.search.setEnabled(available)

    def populate(self, job, cues):
        self.loading = True
        if job is not self.job:
            self.search.clear()
        self.job, self.original = job, list(cues)
        self.name.setText(job.source.name if job is not None else "Select a translated file to review.")
        self.error.clear()
        pair = job.pair if job and job.pair else DEFAULT_PAIR
        headers = ["#", "Start Time", "End Time",
                   f"{language_name(pair[0])} Source" if pair[0] != "auto" else "Source Text",
                   f"{language_name(pair[1])} Translation"]
        self.table.setHorizontalHeaderLabels(headers)
        suffix = job.source.suffix.lower() if job else ""
        if suffix == ".srt":
            self.render.setText("Export Edited Subtitles")
        elif suffix in {".mp3", ".wav", ".m4a"}:
            self.render.setText("Re-Export with Edited Subtitles")
        else:
            self.render.setText("Re-Render Video with Edited Subtitles")
        self.table.setRowCount(len(cues))
        fonts = {}
        for column, language in enumerate(pair, 3):
            fonts[column] = QFont()
            fonts[column].setFamilies(subtitle_fonts(language)[:8])
        for row, cue in enumerate(cues):
            for column, text in enumerate((str(row + 1), format_time(cue.start), format_time(cue.end),
                                           cue.chinese, cue.khmer)):
                item = QTableWidgetItem(text)
                if column == 0:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                if column in fonts:
                    item.setFont(fonts[column])
                self.table.setItem(row, column, item)
        self.dirty = False
        self.loading = False
        self.set_available(job is not None)
        self.repair_flagged.setVisible(self.repair_enabled and pair[1] == "km" and any(
            re.search(r"[\u0e00-\u0eff\u3400-\u9fff]", cue.khmer)
            or (any(char.isalpha() for char in cue.chinese) and any(char.isalpha() for char in cue.khmer)
                and not re.search(r"[\u1780-\u17a2]", cue.khmer))
            or (re.search(r"[\u3400-\u9fff]", cue.chinese) and len(cue.khmer) > max(24, 6 * len(cue.chinese)))
            or re.search(r"(.{6,80}?)(?:\s*\1){2}", cue.khmer, re.DOTALL)
            for cue in cues
        ))
        if cues and self.table.currentRow() < 0:
            self.table.setCurrentCell(0, 3)
        self.filter_cues()

    def filter_cues(self, *_):
        if self.loading:
            return
        query = self.search.text().strip().casefold()
        matches = 0
        first_match = None
        for row in range(self.table.rowCount()):
            text = " ".join(self.table.item(row, column).text() for column in range(1, 5))
            matched = query in text.casefold()
            self.table.setRowHidden(row, not matched)
            matches += matched
            if matched and first_match is None:
                first_match = row
        current = self.table.currentRow()
        if first_match is not None and (current < 0 or self.table.isRowHidden(current)):
            self.table.setCurrentCell(first_match, 3)
        self.cue_count.setText(f"{matches:,} / {self.table.rowCount():,} cues")
        self.preview_cue()

    def preview_cue(self):
        if self.loading:
            return
        row = self.table.currentRow()
        if row < 0 or self.table.isRowHidden(row) or self.table.item(row, 4) is None:
            self.preview.setText("")
            self.preview.hide()
            return
        item = self.table.item(row, 4)
        self.preview.setFont(item.font())
        self.preview.setText(item.text())
        self.preview.setVisible(bool(item.text()))

    def changed(self, *_):
        if not self.loading:
            self.dirty = True
            self.error.setText("Unsaved subtitle edits")
            self.preview_cue()

    def collect(self):
        cues = []
        for row, original in enumerate(self.original):
            values = [self.table.item(row, column).text() for column in range(1, 5)]
            try:
                cues.append(edited_cue(original, *values))
            except ValueError as error:
                raise ValueError(f"Cue {row + 1}: {error}") from error
        return cues

    def import_translation(self):
        if self.job is None:
            return
        filename, _ = QFileDialog.getOpenFileName(self, "Import translated subtitles", "", "SubRip subtitles (*.srt)")
        if not filename:
            return
        try:
            incoming = read_srt(filename)
            current = self.collect()
            if [(cue.start, cue.end) for cue in incoming] != [(cue.start, cue.end) for cue in current]:
                raise ValueError("The SRT must match this project's cue count and timestamps.")
        except (OSError, ValueError) as error:
            self.error.setText(str(error))
            return
        self.loading = True
        for row, cue in enumerate(incoming):
            self.table.item(row, 4).setText(cue.chinese)
        self.loading = False
        self.filter_cues()
        self.changed()
        self.error.setText(f"Imported {len(incoming):,} translated cues. Save or re-render to apply them.")

    def submit(self, render):
        if self.job is None:
            return
        try:
            cues = self.collect()
        except ValueError as error:
            self.error.setText(str(error))
            return
        self.save_requested.emit(self.job, cues, render)
