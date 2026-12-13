from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QFileDialog,
    QGroupBox, QHBoxLayout, QLabel, QMessageBox, QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget,
)

from .settings_layout import WrappingField, WrappingSelector, responsive_form
from ..config import BROWSERS, CREATOR_TEMPLATE, DEFAULT_TEMPLATE, QUALITIES, output_template, profile_download_options, validate_template

from ..platforms import platform_name, source_profile_name

OUTPUT_LAYOUTS = {
    "Platform and profile folders": DEFAULT_TEMPLATE,
    "Platform and creator folders": CREATOR_TEMPLATE,
    "Platform folders": "{Platform}/{Sanitized_Title}_{ID}.{ext}",
    "One download folder": "{Sanitized_Title}_{ID}.{ext}",
}


class SettingsDialog(QDialog):
    def __init__(self, settings, parent=None, source=None):
        super().__init__(parent)
        self.settings = settings
        self.source = source
        self.defaults = settings
        effective = profile_download_options(settings, source) if source else settings
        self.setWindowTitle("Profile Download Settings · Shadow" if source else "Shadow Settings")
        width = self.screen().availableGeometry().width()
        height = self.screen().availableGeometry().height()
        self.resize(min(760, width - 30), min(690, height - 60))
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)
        layout = QVBoxLayout(content)
        download_group = QGroupBox("Downloads")
        form = responsive_form(download_group)
        self.inherit_output = QCheckBox("Use the default download folder and layout")
        if source:
            saved = settings.profiles.get(source)
            saved = saved if isinstance(saved, dict) else {}
            self.inherit_output.setChecked(not (saved.get("root") or saved.get("template")))
            form.addRow(self.inherit_output)
        self.root = WrappingField(effective.root)
        choose = QPushButton("Browse…")
        choose.clicked.connect(self.browse)
        folder = QHBoxLayout()
        folder.addWidget(self.root)
        folder.addWidget(choose)
        form.addRow("Download folder", folder)
        self.layout_choice = WrappingSelector()
        self.layout_choice.addItems((*OUTPUT_LAYOUTS, "Custom template"))
        self.layout_choice.setCurrentText(next((name for name, template in OUTPUT_LAYOUTS.items()
                                                if template == effective.template), "Custom template"))
        form.addRow("Output layout", self.layout_choice)
        self.template = WrappingField(effective.template)
        form.addRow("Folder and filename template", self.template)
        fields = QLabel("{Platform}, {Source_Profile}, {Creator_Handle}, {Upload_Date}, {Sanitized_Title}, {ID}, {ext}")
        fields.setWordWrap(True)
        form.addRow("", fields)
        self.preview = WrappingField(read_only=True)
        form.addRow("Example output", self.preview)
        self.layout_choice.currentTextChanged.connect(self.apply_layout)
        self.template.textChanged.connect(self.refresh_preview)
        self.root.textChanged.connect(self.refresh_preview)
        self.refresh_preview()
        self.quality = WrappingSelector()
        if source:
            self.quality.addItem(f"Use default ({settings.quality})", "")
        for quality in QUALITIES:
            self.quality.addItem(quality, quality)
        chosen_quality = saved.get("quality") if source else settings.quality
        self.quality.setCurrentIndex(max(0, self.quality.findData(chosen_quality)))
        form.addRow("Download quality", self.quality)
        self.source_preference = WrappingSelector()
        if source:
            self.source_preference.addItem("Use default source preference", None)
        self.source_preference.addItem("Prefer clean source when available", True)
        self.source_preference.addItem("Use any source", False)
        preference = saved.get("prefer_clean") if source else settings.prefer_clean
        self.source_preference.setCurrentIndex(max(0, self.source_preference.findData(preference)))
        form.addRow("Video source", self.source_preference)
        if source:
            self.output_controls = (self.root, choose, self.layout_choice, self.template)
            self.inherit_output.toggled.connect(self.update_inheritance)
            self.update_inheritance(self.inherit_output.isChecked())
            layout.addWidget(download_group)
            self.add_buttons(outer)
            return
        self.concurrency = QSpinBox()
        self.concurrency.setRange(1, 5)
        self.concurrency.setValue(settings.concurrency)
        form.addRow("Concurrent downloads", self.concurrency)
        self.archive = QCheckBox("Skip items recorded in download_archive.txt")
        self.archive.setChecked(settings.archive)
        form.addRow("Archive", self.archive)
        layout.addWidget(download_group)
        browser_group = QGroupBox("Browser Session")
        form = responsive_form(browser_group)
        self.browser = WrappingSelector()
        self.browser.addItems(BROWSERS)
        self.browser.setCurrentText(settings.browser)
        self.browser.setToolTip("Use cookies from your local browser profile. Safari is available on macOS only.")
        form.addRow("Browser cookies", self.browser)
        self.browser_profile = WrappingField(settings.browser_profile)
        self.browser_profile.setPlaceholderText("Optional, for example Default or Profile 2")
        self.browser_profile.setToolTip("Browser profile directory name or path used by yt-dlp.")
        self.browser_profile.setEnabled(settings.browser != "None")
        self.browser.currentTextChanged.connect(lambda browser: self.browser_profile.setEnabled(browser != "None"))
        form.addRow("Browser profile", self.browser_profile)
        layout.addWidget(browser_group)
        display_group = QGroupBox("Display")
        display = responsive_form(display_group)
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
        self.add_buttons(outer)

    def add_buttons(self, layout):
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def update_inheritance(self, checked):
        for control in self.output_controls:
            control.setEnabled(not checked)
        self.refresh_preview()

    def apply_layout(self, name):
        if name in OUTPUT_LAYOUTS:
            self.template.setText(OUTPUT_LAYOUTS[name])
        self.refresh_preview()

    def refresh_preview(self, *_):
        template = self.template.text().strip()
        name = next((name for name, candidate in OUTPUT_LAYOUTS.items() if template == candidate), "Custom template")
        if self.layout_choice.currentText() != name and template not in OUTPUT_LAYOUTS.values():
            previous = self.layout_choice.blockSignals(True)
            self.layout_choice.setCurrentText(name)
            self.layout_choice.blockSignals(previous)
        try:
            root = self.root.text().strip()
            if self.source and self.inherit_output.isChecked():
                root, template = self.defaults.root, self.defaults.template
            if not root:
                raise ValueError("Choose a download folder.")
            platform = platform_name("", self.source) if self.source else "TikTok"
            profile = source_profile_name(self.source, "example_profile") if self.source else "example_profile"
            path = output_template(root, template, Platform=platform, Source_Profile=profile,
                                   Creator_Handle="example_creator", Upload_Date="2026-12-13",
                                   Sanitized_Title="Example Video", ID="12345")
            self.preview.setText((path.removesuffix("%(ext)s") + "mp4").replace("%%", "%"))
        except (ValueError, OSError, RuntimeError) as error:
            self.preview.setText(str(error))

    def browse(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose download folder", self.root.text())
        if folder:
            self.root.setText(folder)

    def accept(self):
        quality = self.quality.currentData()
        clean = self.source_preference.currentData()
        overrides = {"quality": quality} if quality else {}
        if type(clean) is bool:
            overrides["prefer_clean"] = clean
        if self.source and self.inherit_output.isChecked():
            self.store_profile(overrides)
            return
        try:
            validate_template(self.template.text().strip())
            if not self.root.text().strip():
                raise ValueError("Choose a download folder.")
            root = Path(self.root.text().strip()).expanduser().resolve()
            root.mkdir(parents=True, exist_ok=True)
        except (ValueError, OSError) as error:
            QMessageBox.warning(self, "Check settings", str(error))
            return
        if self.source:
            overrides.update(root=str(root), template=self.template.text().strip())
            self.store_profile(overrides)
            return
        self.settings.quality = quality
        self.settings.prefer_clean = clean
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

    def store_profile(self, override):
        if override:
            self.settings.profiles[self.source] = override
        else:
            self.settings.profiles.pop(self.source, None)
        super().accept()
