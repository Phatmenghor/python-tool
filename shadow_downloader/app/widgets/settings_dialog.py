from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QSpinBox, QVBoxLayout,
)

from ..config import BROWSERS, validate_template


class SettingsDialog(QDialog):
    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle("Shadow settings")
        self.setMinimumWidth(660)
        layout = QVBoxLayout(self)
        download_group = QGroupBox("Downloads")
        form = QFormLayout(download_group)
        self.root = QLineEdit(settings.root)
        choose = QPushButton("Browse…")
        choose.clicked.connect(self.browse)
        folder = QHBoxLayout()
        folder.addWidget(self.root)
        folder.addWidget(choose)
        form.addRow("Download folder", folder)
        self.template = QLineEdit(settings.template)
        form.addRow("Folder and filename template", self.template)
        fields = QLabel("{Platform}, {Creator_Handle}, {Upload_Date}, {Sanitized_Title}, {ID}, {ext}")
        fields.setWordWrap(True)
        form.addRow("", fields)
        self.concurrency = QSpinBox()
        self.concurrency.setRange(1, 5)
        self.concurrency.setValue(settings.concurrency)
        form.addRow("Concurrent downloads", self.concurrency)
        self.archive = QCheckBox("Skip items recorded in download_archive.txt")
        self.archive.setChecked(settings.archive)
        form.addRow("Archive", self.archive)
        layout.addWidget(download_group)
        browser_group = QGroupBox("Browser Session")
        form = QFormLayout(browser_group)
        self.browser = QComboBox()
        self.browser.addItems(BROWSERS)
        self.browser.setCurrentText(settings.browser)
        self.browser.setToolTip("Use cookies from your local browser profile. Safari is available on macOS only.")
        form.addRow("Browser cookies", self.browser)
        self.browser_profile = QLineEdit(settings.browser_profile)
        self.browser_profile.setPlaceholderText("Optional, for example Default or Profile 2")
        self.browser_profile.setToolTip("Browser profile directory name or path used by yt-dlp.")
        self.browser_profile.setEnabled(settings.browser != "None")
        self.browser.currentTextChanged.connect(lambda browser: self.browser_profile.setEnabled(browser != "None"))
        form.addRow("Browser profile", self.browser_profile)
        layout.addWidget(browser_group)
        display_group = QGroupBox("Display")
        display = QFormLayout(display_group)
        self.font_size = QSpinBox()
        self.font_size.setRange(12, 20)
        self.font_size.setSuffix(" px")
        self.font_size.setValue(settings.font_size)
        self.wrap_titles = QCheckBox("Wrap long video titles in the table")
        self.wrap_titles.setChecked(settings.wrap_titles)
        self.show_thumbnails = QCheckBox("Show video thumbnails")
        self.show_thumbnails.setChecked(settings.show_thumbnails)
        display.addRow("Text size", self.font_size)
        display.addRow(self.wrap_titles)
        display.addRow(self.show_thumbnails)
        layout.addWidget(display_group)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def browse(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose download folder", self.root.text())
        if folder:
            self.root.setText(folder)

    def accept(self):
        try:
            validate_template(self.template.text().strip())
            if not self.root.text().strip():
                raise ValueError("Choose a download folder.")
            root = Path(self.root.text().strip()).expanduser().resolve()
            root.mkdir(parents=True, exist_ok=True)
        except (ValueError, OSError) as error:
            QMessageBox.warning(self, "Check settings", str(error))
            return
        self.settings.root = str(root)
        self.settings.template = self.template.text().strip()
        self.settings.browser = self.browser.currentText()
        self.settings.browser_profile = self.browser_profile.text().strip()
        self.settings.font_size = self.font_size.value()
        self.settings.wrap_titles = self.wrap_titles.isChecked()
        self.settings.show_thumbnails = self.show_thumbnails.isChecked()
        self.settings.concurrency = self.concurrency.value()
        self.settings.archive = self.archive.isChecked()
        super().accept()
