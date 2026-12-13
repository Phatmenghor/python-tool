from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QAbstractItemView, QHBoxLayout, QHeaderView, QPlainTextEdit, QStyledItemDelegate, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..config import FONTS
from ..srt_utils import edited_cue, format_time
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
        toolbar.addWidget(self.save)
        toolbar.addWidget(self.render)
        layout.addLayout(toolbar)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["#", "Start Time", "End Time", "Chinese Source", "Khmer Translation"])
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(62)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        for column in (3, 4):
            self.table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
            self.table.setItemDelegateForColumn(column, MultilineDelegate(self.table))
        self.table.itemChanged.connect(self.changed)
        layout.addWidget(self.table, 1)
        self.error = muted()
        layout.addWidget(self.error)
        self.set_available(False)

    def set_available(self, available):
        self.save.setEnabled(available)
        self.render.setEnabled(available)
        self.table.setEnabled(available)

    def populate(self, job, cues):
        self.loading = True
        self.job, self.original = job, list(cues)
        self.name.setText(job.source.name if job is not None else "Select a translated file to review.")
        self.error.clear()
        self.table.setRowCount(len(cues))
        khmer_font = QFont()
        khmer_font.setFamilies(list(FONTS))
        for row, cue in enumerate(cues):
            for column, text in enumerate((str(row + 1), format_time(cue.start), format_time(cue.end),
                                           cue.chinese, cue.khmer)):
                item = QTableWidgetItem(text)
                if column == 0:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                if column == 4:
                    item.setFont(khmer_font)
                self.table.setItem(row, column, item)
        self.dirty = False
        self.loading = False
        self.set_available(job is not None)

    def changed(self, *_):
        if not self.loading:
            self.dirty = True
            self.error.setText("Unsaved subtitle edits")

    def collect(self):
        cues = []
        for row, original in enumerate(self.original):
            values = [self.table.item(row, column).text() for column in range(1, 5)]
            try:
                cues.append(edited_cue(original, *values))
            except ValueError as error:
                raise ValueError(f"Cue {row + 1}: {error}") from error
        return cues

    def submit(self, render):
        if self.job is None:
            return
        try:
            cues = self.collect()
        except ValueError as error:
            self.error.setText(str(error))
            return
        self.save_requested.emit(self.job, cues, render)
