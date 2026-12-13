"""Modeless activity log that stays live while the workspace is in use."""
from PySide6.QtCore import QTime, Qt
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QDialogButtonBox, QHBoxLayout, QPlainTextEdit,
    QPushButton, QVBoxLayout,
)


class ActivityLog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent, Qt.WindowType.Window)
        self.setWindowTitle("Activity Log · Shadow Translator")
        self.resize(830, 450)
        layout = QVBoxLayout(self)
        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setMaximumBlockCount(3000)
        self.output.setAccessibleName("Live activity log")
        layout.addWidget(self.output, 1)
        toolbar = QHBoxLayout()
        self.follow = QCheckBox("Follow latest")
        self.follow.setChecked(True)
        self.follow.toggled.connect(self.follow_latest)
        toolbar.addWidget(self.follow)
        toolbar.addStretch()
        copy = QPushButton("Copy Log")
        copy.clicked.connect(lambda: QApplication.clipboard().setText(self.output.toPlainText()))
        toolbar.addWidget(copy)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.close)
        toolbar.addWidget(buttons)
        layout.addLayout(toolbar)

    def follow_latest(self, enabled):
        if enabled:
            scrollbar = self.output.verticalScrollBar()
            scrollbar.setValue(scrollbar.maximum())

    def append(self, message):
        scrollbar = self.output.verticalScrollBar()
        position = scrollbar.value()
        self.output.appendPlainText(f"{QTime.currentTime().toString('HH:mm:ss')}  {message}")
        if self.follow.isChecked():
            self.follow_latest(True)
        else:
            scrollbar.setValue(position)

    def open_window(self):
        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        self.raise_()
        self.activateWindow()
