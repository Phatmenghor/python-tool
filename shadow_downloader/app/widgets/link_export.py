"""Preview a URL-only text export before choosing a destination."""
from datetime import datetime
from itertools import count
from pathlib import Path

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QPlainTextEdit, QVBoxLayout

from ..config import sanitize
from ..platforms import source_profile_name
from ..workers import export_links
from .selector import ReadableSelector

COMBINED = "One combined text file"
PER_PROFILE = "One text file per profile (folder)"


def profile_link_files(groups):
    files = {}
    used = set()
    for source, links in groups.items():
        stem = sanitize(source_profile_name(source, "profile") if source else "unassigned-links", 85)
        name = f"{stem}.txt"
        suffix = 2
        while name.casefold() in used:
            name = f"{stem}-{suffix}.txt"
            suffix += 1
        used.add(name.casefold())
        files[name] = list(dict.fromkeys(links))
    return files


def save_profile_link_folder(parent, files):
    name = datetime.now().strftime("Shadow Links %Y-%m-%d %H%M%S")
    parent = Path(parent)
    for suffix in count(1):
        folder = parent / (name if suffix == 1 else f"{name} ({suffix})")
        try:
            folder.mkdir()
        except FileExistsError:
            continue
        break
    for name, links in files.items():
        export_links(folder / name, links)
    return folder


class LinkExportDialog(QDialog):
    def __init__(self, scopes, parent=None, *, groups=None):
        super().__init__(parent)
        self.scopes = {name: list(dict.fromkeys(links)) for name, links in scopes.items()}
        self.groups = groups or {}
        self.setWindowTitle("Save Links for Later")
        self.resize(630, 395)
        layout = QVBoxLayout(self)
        self.scope = ReadableSelector()
        self.scope.setAccessibleName("Links to export")
        self.scope.addItems(self.scopes)
        layout.addWidget(self.scope)
        self.layout_choice = ReadableSelector()
        self.layout_choice.setAccessibleName("Text file layout")
        self.layout_choice.addItem(COMBINED)
        if self.groups:
            self.layout_choice.addItem(PER_PROFILE)
        layout.addWidget(self.layout_choice)
        self.status = QLabel()
        layout.addWidget(self.status)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setAccessibleName("Text file preview")
        layout.addWidget(self.preview)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.save = buttons.button(QDialogButtonBox.StandardButton.Save)
        self.save.setText("Choose Save Location…")
        layout.addWidget(buttons)
        self.scope.currentTextChanged.connect(self.refresh)
        self.layout_choice.currentTextChanged.connect(self.refresh)
        self.refresh()

    def links(self):
        return self.scopes[self.scope.currentText()]

    def files(self):
        return profile_link_files(self.groups.get(self.scope.currentText(), {}))

    def grouped(self):
        return self.layout_choice.currentText() == PER_PROFILE

    def suggested_name(self):
        files = self.files()
        return next(iter(files)) if len(files) == 1 else "shadow-links.txt"

    def refresh(self):
        links = self.links()
        if self.grouped():
            files = self.files()
            lines = [f"{name}  ·  {len(urls):,} links" for name, urls in files.items()]
            self.status.setText(f"{len(files):,} text files in one folder")
            self.preview.setPlainText("\n".join(lines))
            self.save.setText("Choose Export Folder…")
            self.save.setEnabled(bool(files))
        else:
            self.status.setText(f"{len(links):,} links · One URL per line")
            self.preview.setPlainText("\n".join(links))
            self.save.setText("Choose Save Location…")
            self.save.setEnabled(bool(links))
