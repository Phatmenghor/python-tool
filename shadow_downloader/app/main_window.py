"""Main window and shared scheduler for independent platform queues."""
from collections import deque
from dataclasses import replace
from pathlib import Path
import os
import shutil
import subprocess
import sys

from PySide6.QtCore import QByteArray, QThreadPool, QTimer, Qt
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QInputDialog, QLabel, QMainWindow, QSpinBox,
    QStackedWidget, QVBoxLayout, QWidget,
)

from .config import Config, profile_download_options
from .platforms import ALL_PLATFORMS, MIXED_PLATFORMS, PLATFORMS, workspace_for_links
from .theme import DARK_THEME, progress_bar
from .widgets.activity_log import ActivityLog
from .widgets.platform_tab import PlatformTab, button
from .widgets.settings_dialog import SettingsDialog
from .widgets.website_preview import WebsitePreviewDialog
from .widgets.selector import ReadableSelector
from .workers import DOWNLOAD_UNAVAILABLE, TERMINAL, DownloadWorker, FetchWorker, clipboard_links, parse_links

QUEUED = Qt.ConnectionType.QueuedConnection
CUSTOM_WORKSPACE = "Add custom platform…"


class MainWindow(QMainWindow):
    def __init__(self, config=None):
        super().__init__()
        self.config = config or Config()
        self.settings = self.config.load()
        self.setWindowTitle("Shadow")
        self.resize(1270, 760)
        self.setMinimumSize(1050, 600)
        self.setStyleSheet(DARK_THEME)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(5)
        self.fetch_pool = QThreadPool(self)
        self.fetch_pool.setMaxThreadCount(3)
        self.pending = deque()
        self.running = {}
        self.fetchers = {}
        self.batch = {}
        self.closing = False
        self.build()
        self.apply_display()
        self.restore_workspaces()
        if self.settings.geometry:
            self.restoreGeometry(QByteArray.fromBase64(self.settings.geometry.encode("ascii", "ignore")))
        self.update_summary()
        self.update_monitor_visibility()

    def build(self):
        base = QWidget()
        layout = QVBoxLayout(base)
        layout.setContentsMargins(18, 12, 18, 14)
        top = QHBoxLayout()
        brand = QLabel("Shadow")
        brand.setObjectName("brand")
        top.addWidget(brand)
        top.addSpacing(12)
        self.platform_picker = ReadableSelector()
        self.platform_picker.setAccessibleName("Platform workspace")
        self.platform_picker.addItems((ALL_PLATFORMS, *PLATFORMS, CUSTOM_WORKSPACE))
        self.platform_picker.activated.connect(self.change_platform)
        top.addWidget(self.platform_picker)
        paste = button("Paste && Fetch", self.paste_and_fetch)
        paste.setToolTip("Read copied video or profile links and open the matching platform automatically.")
        top.addWidget(paste)
        top.addWidget(button("Website Preview…", self.open_website_preview))
        top.addStretch()
        self.fetch_activity = QLabel()
        self.fetch_activity.setObjectName("muted")
        self.fetch_activity.hide()
        top.addWidget(self.fetch_activity)
        ffmpeg = QLabel("FFmpeg ready" if shutil.which("ffmpeg") and shutil.which("ffprobe") else "FFmpeg unavailable")
        ffmpeg.setObjectName("muted")
        ffmpeg.setToolTip("FFmpeg and FFprobe are required for stream merging, conversion, and audio presets.")
        top.addWidget(ffmpeg)
        top.addWidget(button("Open Folder", self.open_folder))
        top.addWidget(button("Settings", self.edit_settings))
        layout.addLayout(top)
        self.tabs = QStackedWidget()
        self.tabs.currentChanged.connect(self.sync_platform_picker)
        self.tabs.currentChanged.connect(self.update_monitor_visibility)
        layout.addWidget(self.tabs, 1)
        self.activity_log = ActivityLog(self)
        footer = QHBoxLayout()
        footer.addWidget(button("Activity Log", self.activity_log.open_window))
        self.summary = QLabel()
        footer.addWidget(self.summary)
        self.overall = progress_bar()
        footer.addWidget(self.overall, 1)
        self.bandwidth = QLabel()
        footer.addWidget(self.bandwidth)
        self.latest = QLabel()
        self.latest.setMaximumWidth(270)
        footer.addWidget(self.latest)
        self.concurrency_label = QLabel("Concurrent")
        footer.addWidget(self.concurrency_label)
        self.concurrency = QSpinBox()
        self.concurrency.setRange(1, 5)
        self.concurrency.setValue(self.settings.concurrency)
        self.concurrency.valueChanged.connect(self.change_concurrency)
        footer.addWidget(self.concurrency)
        layout.addLayout(footer)
        self.setCentralWidget(base)

    def restore_workspaces(self):
        saved = self.settings.tabs
        active = saved[max(0, min(self.settings.active_tab, len(saved) - 1))]
        legacy = self.settings.preferences.pop("Universal Batch", {})
        if isinstance(legacy, dict) and legacy:
            mixed = self.settings.preferences.get(ALL_PLATFORMS)
            mixed = mixed if isinstance(mixed, dict) else {}
            left, right = mixed.get("url"), legacy.get("url")
            urls = [value for value in (left, right) if isinstance(value, str)]
            self.settings.preferences[ALL_PLATFORMS] = legacy | mixed | {"url": "\n".join(parse_links("\n".join(urls)))}
        for platform in saved:
            self.add_tab(platform, activate=False)
        self.add_tab(ALL_PLATFORMS, activate=False)
        self.add_tab(active)

    def sync_platform_picker(self, index):
        tab = self.tabs.widget(index)
        if tab is not None:
            self.platform_picker.setCurrentText(tab.platform)

    def change_platform(self, index):
        name = self.platform_picker.itemText(index)
        if name == CUSTOM_WORKSPACE:
            name, accepted = QInputDialog.getText(self, "Custom platform", "Platform name")
            name = name.strip()[:64]
            if not accepted or not name or name.casefold() == CUSTOM_WORKSPACE.casefold():
                self.sync_platform_picker(self.tabs.currentIndex())
                return
        self.add_tab(name)
        self.sync_platform_picker(self.tabs.currentIndex())

    def add_tab(self, platform, activate=True):
        if platform in MIXED_PLATFORMS:
            platform = ALL_PLATFORMS
        for index in range(self.tabs.count()):
            current = self.tabs.widget(index)
            if current.platform.casefold() == platform.casefold():
                if activate:
                    self.tabs.setCurrentIndex(index)
                return current
        tab = PlatformTab(platform, self.settings.preferences.get(platform))
        tab.apply_display(self.settings)
        tab.fetch_requested.connect(self.fetch)
        tab.download_requested.connect(self.enqueue)
        tab.profile_download_requested.connect(self.enqueue)
        tab.workspace_download_requested.connect(self.enqueue_all_profiles)
        tab.profile_settings_changed.connect(self.persist)
        tab.open_output_requested.connect(self.open_folder)
        tab.fetch_monitor.source_updated.connect(self.update_monitor_visibility)
        tab.cancel_requested.connect(self.cancel_tab)
        tab.cancel_fetch_requested.connect(self.stop_fetch)
        tab.pause_requested.connect(self.pause_tab)
        tab.log.connect(self.log)
        if self.platform_picker.findText(platform) < 0:
            self.platform_picker.insertItem(self.platform_picker.count() - 1, platform)
        index = self.tabs.addWidget(tab)
        if activate:
            self.tabs.setCurrentIndex(index)
        return tab

    def open_mixed_tab(self):
        self.add_tab(ALL_PLATFORMS)

    def close_tab(self, index):
        tab = self.tabs.widget(index)
        if self.tabs.count() <= 1:
            self.log("Keep at least one platform tab open.")
        elif tab in self.fetchers or any(key[0] is tab for key in self.running) or any(key[0] is tab for key in self.pending):
            self.log("Cancel the tab's tasks and wait for them to finish before closing it.")
        else:
            self.remember_tab(tab)
            self.tabs.removeWidget(tab)
            self.batch = {key: state for key, state in self.batch.items() if key[0] is not tab}
            tab.deleteLater()
            self.update_summary()

    def paste_and_fetch(self):
        urls = clipboard_links(QApplication.clipboard().text())
        if not urls:
            self.log("Copy a video, profile, or playlist link before using Paste & Fetch.")
            return
        self.submit_links(urls)

    def open_website_preview(self):
        if not hasattr(self, "website_preview"):
            self.website_preview = WebsitePreviewDialog(self)
            self.website_preview.fetch_requested.connect(self.submit_links)
        self.website_preview.show()
        self.website_preview.raise_()
        self.website_preview.activateWindow()

    def submit_links(self, urls):
        tab = self.add_tab(workspace_for_links(urls))
        existing = parse_links(tab.url.toPlainText())
        tab.url.setPlainText("\n".join(dict.fromkeys(existing + urls)))
        if tab in self.fetchers:
            self.log(f"{tab.platform} is still fetching. Your new links are in the workspace.")
            return
        tab.fetch(urls)

    def fetch(self, tab, urls, start, end):
        if tab in self.fetchers or self.closing:
            return
        tab.fetch_monitor.begin(urls)
        worker = FetchWorker(replace(self.settings), urls, start, end)
        self.fetchers[tab] = worker
        self.update_fetch_activity()
        tab.stop_fetch_button.setEnabled(True)
        tab.stop_fetch_button.setText("Stop Fetch")
        tab.stop_fetch_button.show()
        tab.fetch_button.setEnabled(False)
        tab.fetch_button.setText("Fetching…")
        worker.events.video.connect(tab.add_video, QUEUED)
        worker.events.fetch_update.connect(tab.update_fetch_source, QUEUED)
        worker.events.result.connect(lambda status, _, error: tab.fetch_monitor.finish(status == "Cancelled", error), QUEUED)
        worker.events.log.connect(self.log, QUEUED)
        worker.events.done.connect(lambda: self.fetch_done(tab), QUEUED)
        self.fetch_pool.start(worker)

    def update_monitor_visibility(self, *_):
        tab = self.tabs.currentWidget()
        profile_list = bool(tab and tab.video_panel.isHidden())
        for widget in (self.summary, self.overall, self.bandwidth, self.latest, self.concurrency, self.concurrency_label):
            widget.setVisible(not profile_list)
        self.update_fetch_activity()

    def update_fetch_activity(self):
        active = len(self.fetchers)
        self.fetch_activity.setText(f"Fetching in {active} workspace{'s' if active != 1 else ''}")
        tab = self.tabs.currentWidget()
        self.fetch_activity.setVisible(active > 0 and not (tab and tab.video_panel.isHidden()))

    def stop_fetch(self, tab):
        worker = self.fetchers.get(tab)
        if worker is not None:
            tab.stop_fetch_button.setEnabled(False)
            tab.stop_fetch_button.setText("Stopping…")
            worker.control.cancel()

    def fetch_done(self, tab):
        self.fetchers.pop(tab, None)
        self.update_fetch_activity()
        tab.fetch_monitor.finish()
        tab.stop_fetch_button.hide()
        tab.fetch_button.setEnabled(True)
        tab.fetch_button.setText("Fetch Links")
        self.log(f"{tab.platform} fetch finished. {len(tab.videos)} video(s) in the tab.")
        self.finish_close()

    def enqueue_all_profiles(self, tab):
        controls = tab.fetch_monitor
        self.enqueue(tab, [key for key, video in tab.videos.items() if video.sources], use_profile_sources=True,
                     batch_root=controls.output_root, batch_quality=controls.quality.currentData())

    def enqueue(self, tab, keys, source="", *, use_profile_sources=False, batch_root="", batch_quality=""):
        if self.closing:
            return
        eligible = [key for key in keys if key in tab.videos and (tab, key) not in self.running
                    and tab.videos[key].status not in DOWNLOAD_UNAVAILABLE
                    and (not source or source in tab.videos[key].sources)]
        if not eligible:
            self.log(f"{tab.platform}: no eligible videos to queue.")
            return
        if not self.pending and not self.running:
            self.batch.clear()
        settings_by_source = {}
        for key in dict.fromkeys(eligible):
            video = tab.videos[key]
            job_source = next(iter(video.sources), "") if use_profile_sources else source
            if job_source not in settings_by_source:
                settings_by_source[job_source] = (
                    profile_download_options(self.settings, job_source) if job_source else replace(self.settings)
                )
            options = settings_by_source[job_source]
            if batch_root:
                options = replace(options, root=batch_root)
            quality = batch_quality or (options.quality if job_source else tab.quality.currentText())
            token = (tab, key)
            worker = DownloadWorker(options, replace(video), tab.platform,
                                    quality, options.prefer_clean if job_source else tab.clean.isChecked(), source=job_source)
            self.pending.append((tab, key, worker))
            self.batch[token] = ("Queued", 0, 0)
            video.status, video.progress, video.speed, video.eta, video.error = "Queued", 0, 0, None, ""
            tab.update_row(key)
        self.schedule()

    def schedule(self):
        while not self.closing and len(self.running) < self.settings.concurrency:
            entry = next((entry for entry in self.pending if not entry[0].paused), None)
            if entry is None:
                break
            self.pending.remove(entry)
            tab, key, worker = entry
            token = (tab, key)
            self.running[token] = worker
            worker.events.progress.connect(lambda status, percent, speed, eta, job=token:
                                           self.update_job(job, status, percent, speed, eta), QUEUED)
            worker.events.result.connect(lambda status, path, error, job=token:
                                         self.finish_job(job, status, path, error), QUEUED)
            worker.events.log.connect(self.log, QUEUED)
            worker.events.done.connect(lambda job=token: self.job_done(job), QUEUED)
            self.pool.start(worker)
        self.update_summary()

    def update_job(self, token, status, percent, speed, eta):
        tab, key = token
        video = tab.videos[key]
        video.status, video.progress, video.speed, video.eta = status, max(video.progress, percent), speed, eta
        self.batch[token] = (status, video.progress, speed)
        tab.update_row(key)
        self.update_summary()

    def finish_job(self, token, status, path, error):
        tab, key = token
        video = tab.videos[key]
        video.path, video.error = path, error
        percent = 100 if status in {"Completed", "Skipped (Exists)"} else video.progress
        self.update_job(token, status, percent, 0, None)
        self.log(f"{tab.platform} · {status} · {video.title}" + (f" · {error}" if error else ""))

    def job_done(self, token):
        self.running.pop(token, None)
        self.schedule()
        self.finish_close()

    def pause_tab(self, tab, paused):
        for token, worker in self.running.items():
            if token[0] is tab:
                worker.control.pause(paused)
        self.schedule()

    def cancel_tab(self, tab):
        if tab in self.fetchers:
            self.fetchers[tab].control.cancel()
        for entry in tuple(self.pending):
            if entry[0] is tab:
                self.pending.remove(entry)
                self.finish_job(entry[:2], "Cancelled", None, "")
        for token, worker in self.running.items():
            if token[0] is tab:
                worker.control.cancel()
        if tab.paused:
            tab.toggle_pause()
        self.update_summary()

    def update_summary(self):
        total = len(self.batch)
        done = sum(status in TERMINAL for status, _, _ in self.batch.values())
        success = sum(status in {"Completed", "Skipped (Exists)"} for status, _, _ in self.batch.values())
        progress = sum(100 if status in TERMINAL else percent for status, percent, _ in self.batch.values())
        rate = sum(speed for (tab, _), (_, _, speed) in self.batch.items() if not tab.paused)
        self.summary.setText(f"{success} / {total} completed · {total - done} remaining")
        self.overall.setValue(round(progress / total) if total else 0)
        self.bandwidth.setText(f"{rate / 1_000_000:.2f} MB/s")

    def change_concurrency(self, value):
        self.settings.concurrency = value
        self.schedule()

    def log(self, message):
        self.activity_log.append(message)
        line = message.splitlines()[0] if message else ""
        self.latest.setText(line[:36] + ("…" if len(line) > 36 else ""))
        self.latest.setToolTip(line)

    def open_folder(self, folder=None):
        try:
            path = Path(folder or self.settings.root).expanduser().resolve()
            path.mkdir(parents=True, exist_ok=True)
            if sys.platform == "win32":
                os.startfile(str(path))
            else:
                command = "open" if sys.platform == "darwin" else "xdg-open"
                subprocess.Popen([command, str(path)])
        except OSError as error:
            self.log(str(error))

    def edit_settings(self):
        dialog = SettingsDialog(self.settings, self)
        if dialog.exec():
            self.concurrency.setValue(self.settings.concurrency)
            self.apply_display()
            self.persist()

    def apply_display(self):
        self.setStyleSheet(DARK_THEME.replace("font-size: 13px", f"font-size: {self.settings.font_size}px"))
        for index in range(self.tabs.count()):
            self.tabs.widget(index).apply_display(self.settings)

    def remember_tab(self, tab):
        self.settings.preferences[tab.platform] = {
            "url": tab.url.toPlainText(), "clean": tab.clean.isChecked(), "quality": tab.quality.currentText(),
            "from_date": tab.from_date.date().toString("yyyy-MM-dd"),
            "to_date": tab.to_date.date().toString("yyyy-MM-dd"), "date_enabled": tab.date_enabled.isChecked(),
        }

    def persist(self):
        self.settings.tabs = [self.tabs.widget(index).platform for index in range(self.tabs.count())]
        self.settings.active_tab = self.tabs.currentIndex()
        self.settings.geometry = bytes(self.saveGeometry().toBase64()).decode("ascii")
        for index in range(self.tabs.count()):
            self.remember_tab(self.tabs.widget(index))
        try:
            self.config.save(self.settings)
        except OSError as error:
            self.log(f"Could not save settings: {error}")

    def closeEvent(self, event):
        if self.running or self.fetchers:
            event.ignore()
            if not self.closing:
                self.closing = True
                for index in range(self.tabs.count()):
                    self.cancel_tab(self.tabs.widget(index))
                self.log("Waiting for active workers to stop…")
            return
        self.persist()
        event.accept()

    def finish_close(self):
        if self.closing and not self.running and not self.fetchers:
            QTimer.singleShot(0, self.close)
