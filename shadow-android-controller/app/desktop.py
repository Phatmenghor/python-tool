"""PySide6 device console and background task coordination."""
from functools import partial
import json
from pathlib import Path
import re
import threading
import time
from uuid import uuid4
from xml.etree import ElementTree

import os
import shutil

try:
    import psutil
except ImportError:
    psutil = None
from PySide6.QtCore import QByteArray, QObject, QRunnable, Qt, QThreadPool, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QImage, QPixmap
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
    QListWidget, QMainWindow, QMessageBox, QPlainTextEdit, QPushButton, QSizePolicy, QSpinBox, QStackedWidget,
    QTableWidget, QTableWidgetItem, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from .android import Android, SDK, shared_path
from .ldplayer import LDPlayer
from .store import Store
from .theme import style
from . import workflow


class Result(QObject):
    done = Signal(object, str, float)


class Job(QRunnable):
    def __init__(self, operation):
        super().__init__()
        self.operation = operation
        self.result = Result()

    def run(self):
        started = time.monotonic()
        value, error = None, ""
        try:
            value = self.operation()
        except Exception as exc:
            error = str(exc)
        self.result.done.emit(value, error, time.monotonic() - started)


class Screen(QLabel):
    gesture = Signal(tuple, tuple, int)

    def __init__(self):
        super().__init__("Select an ADB-authorized device to preview its screen")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.setMinimumSize(340, 340)
        self.image = QPixmap()
        self.down = None

    def frame(self, data):
        self.image = QPixmap.fromImage(QImage.fromData(data, "PNG"))
        if self.image.isNull():
            self.clear_preview("Device returned an invalid image")
        else:
            self.fit()

    def clear_preview(self, message):
        self.image = QPixmap()
        self.setText(message)

    def fit(self):
        if not self.image.isNull():
            self.setPixmap(self.image.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                             Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()

    def point(self, event):
        pixmap = self.pixmap()
        if self.image.isNull() or pixmap.isNull():
            return None
        x = event.position().x() - (self.width() - pixmap.width()) / 2
        y = event.position().y() - (self.height() - pixmap.height()) / 2
        if 0 <= x < pixmap.width() and 0 <= y < pixmap.height():
            return int(x * self.image.width() / pixmap.width()), int(y * self.image.height() / pixmap.height())
        return None

    def mousePressEvent(self, event):
        self.down = self.point(event) if event.button() == Qt.MouseButton.LeftButton else None
        self.started = time.monotonic()

    def mouseReleaseEvent(self, event):
        end = self.point(event)
        if self.down is not None and end is not None:
            self.gesture.emit(self.down, end, max(50, min(2000, int((time.monotonic() - self.started) * 1000))))
        self.down = None


class Window(QMainWindow):
    pages = ("Dashboard", "Devices", "Live Control", "Applications", "UI Inspector", "Automation",
             "File Manager", "Screenshots", "Screen Recordings", "Task Manager", "Monitoring",
             "Logs", "Settings", "About")

    def __init__(self, root):
        super().__init__()
        self.root = root
        self.store = Store(root / "controller.sqlite3")
        self.settings = self.store.settings()
        self.android = Android(SDK.discover())
        self.ldplayer = LDPlayer.discover()
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(5)
        self.live_pool = QThreadPool(self)
        self.live_pool.setMaxThreadCount(1)
        self.jobs = {}
        self.device_list = []
        self.pending_refresh = False
        self.pending_frame = False
        self.record_event = None
        self.workflow_event = None
        self.closing = False
        self.setWindowTitle("Shadow Android Controller")
        self.resize(1260, 780)
        self.setMinimumSize(900, 570)
        self.build()
        if geometry := self.settings.get("geometry"):
            self.restoreGeometry(QByteArray.fromBase64(geometry.encode("ascii")))
        self.apply_theme()
        self.refresh_history()
        self.refresh_artifacts()
        self.refresh_workflows()
        self.refresh_avds()
        self.refresh_ldplayer()
        self.refresh_devices()
        self.watch = QTimer(self, interval=self.refresh_interval.value() * 1000)
        self.watch.timeout.connect(self.refresh_devices)
        self.watch.start()
        self.frames = QTimer(self, interval=350)
        self.frames.timeout.connect(self.preview)
        self.frames.start()
        self.metrics = QTimer(self, interval=2000)
        self.metrics.timeout.connect(self.update_metrics)
        self.metrics.start()
        self.nav.currentRowChanged.connect(lambda _: self.update_metrics())
        self.update_metrics()

    def build(self):
        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(18, 12, 18, 14)
        header = QHBoxLayout()
        title = QLabel("Shadow Android Controller", objectName="brand")
        header.addWidget(title)
        header.addStretch()
        self.device = QComboBox()
        self.device.currentIndexChanged.connect(self.device_changed)
        self.device.addItem("No authorized device", "")
        header.addWidget(self.device)
        self.button(header, "Refresh devices", self.refresh_devices, primary=True)
        outer.addLayout(header)
        body = QHBoxLayout()
        self.nav = QListWidget()
        self.nav.setFixedWidth(175)
        self.nav.addItems(self.pages)
        self.stack = QStackedWidget()
        body.addWidget(self.nav)
        body.addWidget(self.stack, 1)
        outer.addLayout(body, 1)
        self.status = QLabel("Discovering Android SDK…")
        self.status.setWordWrap(True)
        outer.addWidget(self.status)
        builders = (self.dashboard, self.devices_page, self.live_page, self.apps_page, self.inspector_page,
                    self.automation_page, self.files_page, self.screenshots_page, self.recordings_page,
                    self.tasks_page, self.monitor_page, self.logs_page, self.settings_page, self.about_page)
        for name, build in zip(self.pages, builders):
            widget = QWidget()
            layout = QVBoxLayout(widget)
            layout.addWidget(QLabel(name, objectName="section"))
            build(layout)
            self.stack.addWidget(widget)
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.start_page.setCurrentText(self.settings.get("start_page", "Dashboard"))
        self.nav.setCurrentRow(self.start_page.currentIndex())

    def button(self, layout, title, handler, primary=False):
        button = QPushButton(title)
        if primary:
            button.setObjectName("primary")
        button.clicked.connect(handler)
        layout.addWidget(button)
        return button

    def row(self, layout, actions):
        row = QHBoxLayout()
        for title, handler in actions:
            self.button(row, title, handler)
        row.addStretch()
        layout.addLayout(row)
        return row

    def table(self, layout, headers):
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        table.setAlternatingRowColors(True)
        table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(table, 1)
        return table

    def fill(self, table, rows):
        table.setSortingEnabled(False)
        table.setRowCount(len(rows))
        for row, values in enumerate(rows):
            for column, value in enumerate(values):
                table.setItem(row, column, QTableWidgetItem(str(value)))
        table.setSortingEnabled(True)
        table.resizeColumnsToContents()

    def output(self, layout):
        field = QPlainTextEdit()
        field.setReadOnly(True)
        layout.addWidget(field, 1)
        return field

    def serial(self):
        return self.device.currentData() or ""

    def device_changed(self):
        if hasattr(self, "live_screen"):
            self.live_screen.clear_preview("Waiting for device preview…" if self.serial() else "Select an ADB-authorized device")
            self.live_error = ""
            self.packages.clear()
            self.tree.clear()
            self.last_xml = ""
            self.files.clear()

    def submit(self, name, operation, callback=None, *, category="Application", serial="", quiet=False, live=False,
               cancel=None):
        if self.closing:
            return
        key = uuid4().hex
        job = Job(operation)
        self.jobs[key] = (job, name, serial, cancel, live)
        job.result.done.connect(partial(self.finished, key, callback, category, quiet),
                                Qt.ConnectionType.QueuedConnection)
        (self.live_pool if live else self.pool).start(job)
        if not quiet and not live:
            self.status.setText(f"{name}…")
            self.refresh_history()

    def finished(self, key, callback, category, quiet, value, error, duration):
        _, name, serial, _, _ = self.jobs.pop(key)
        if self.closing:
            return
        if name == "Run test workflow":
            self.workflow_event = None
            self.refresh_artifacts()
        elif name == "Record screen":
            self.record_event = None
            self.refresh_artifacts()
        if quiet:
            callback(value, error)
            return
        status = "Failed" if error else "Cancelled" if isinstance(value, str) and value.startswith("Cancelled") else "Completed"
        if not (name == "Touch input" and not error):
            self.store.record(category, serial, name, status, duration)
        if error:
            self.status.setText(f"{name} — {error}")
        else:
            self.status.setText(f"{name} — {status.lower()}")
            if callback:
                callback(value)
        if name != "Touch input" or error:
            self.refresh_history()

    def device_job(self, name, operation, callback=None, **kwargs):
        serial = self.serial()
        if not serial:
            self.status.setText("Select an ADB-authorized device")
            return
        if callback:
            update = lambda result: callback(result) if serial == self.serial() else None
        else:
            update = None
        self.submit(name, partial(operation, serial), update, serial=serial, **kwargs)

    def ask(self, title, prompt, value="", secret=False):
        mode = QLineEdit.EchoMode.Password if secret else QLineEdit.EchoMode.Normal
        text, accepted = QInputDialog.getText(self, title, prompt, mode, value)
        return text.strip() if accepted else ""

    def confirm(self, title, message):
        return QMessageBox.question(self, title, message, QMessageBox.StandardButton.Yes |
                                    QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes

    def dashboard(self, layout):
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.recent = self.table(layout, ("Time", "Category", "Device", "Operation", "Result", "Seconds"))

    def devices_page(self, layout):
        self.device_filter = QLineEdit(placeholderText="Filter devices")
        self.device_filter.textChanged.connect(self.render_devices)
        layout.addWidget(self.device_filter)
        self.devices = self.table(layout, ("Serial", "Provider", "Model", "ADB status"))
        self.devices.cellDoubleClicked.connect(self.select_row_device)
        self.row(layout, (("Inspect selected device", self.inspect_device), ("Pair wireless", partial(self.wireless, "pair")),
                          ("Connect", partial(self.wireless, "connect")), ("Disconnect", partial(self.wireless, "disconnect"))))
        self.avd = QComboBox()
        layout.addWidget(self.avd)
        self.row(layout, (("Refresh AVDs", self.refresh_avds), ("Start AVD", partial(self.start_avd, False)),
                          ("Cold boot AVD", partial(self.start_avd, True)), ("Stop selected emulator", self.stop_avd),
                          ("Restart Android", self.restart_avd)))
        self.row(layout, (("List snapshots", partial(self.snapshot, "list")), ("Save snapshot", partial(self.snapshot, "save")),
                          ("Load snapshot", partial(self.snapshot, "load")), ("Create AVD", self.create_avd), ("Delete AVD", self.delete_avd)))
        if self.ldplayer.executable:
            self.ld_instance = QComboBox()
            self.ld_instance.setAccessibleName("LDPlayer instance")
            layout.addWidget(self.ld_instance)
            self.row(layout, (("Refresh LDPlayer", self.refresh_ldplayer),
                              ("Launch LDPlayer", partial(self.ld_control, "launch")),
                              ("Stop LDPlayer", partial(self.ld_control, "quit")),
                              ("Restart LDPlayer", partial(self.ld_control, "reboot"))))
        self.device_detail = self.output(layout)

    def refresh_ldplayer(self):
        if hasattr(self, "ld_instance"):
            self.submit("List LDPlayer instances", self.ldplayer.instances, self.show_ldplayer, category="Emulator")

    def show_ldplayer(self, rows):
        previous = self.ld_instance.currentData()
        self.ld_instance.clear()
        for index, name, running in rows:
            self.ld_instance.addItem(f"{name} — {'running' if running else 'stopped'}", index)
        if previous is not None and self.ld_instance.findData(previous) >= 0:
            self.ld_instance.setCurrentIndex(self.ld_instance.findData(previous))

    def ld_control(self, action):
        index = self.ld_instance.currentData()
        if index is not None:
            self.submit(f"LDPlayer {action}", partial(self.ldplayer.control, action, index),
                        lambda _: self.refresh_ldplayer(), category="Emulator")

    def select_row_device(self, row, _column):
        serial = self.devices.item(row, 0).text()
        index = self.device.findData(serial)
        if index >= 0:
            self.device.setCurrentIndex(index)
            self.nav.setCurrentRow(self.pages.index("Live Control"))

    def refresh_devices(self):
        if self.pending_refresh:
            return
        self.pending_refresh = True
        self.submit("ADB discovery", self.android.devices, self.discovered, quiet=True)

    def discovered(self, devices, error):
        self.pending_refresh = False
        if error:
            message = error.splitlines()[-1] if error.splitlines() else error
            self.status.setText(f"ADB unavailable — {message}")
            devices = []
        if devices == self.device_list:
            return
        before = self.serial()
        old = {device.serial: device.status for device in self.device_list}
        current = {device.serial: device.status for device in devices}
        for serial in old.keys() | current.keys():
            if old.get(serial) != current.get(serial):
                self.store.record("Connection", serial, "ADB status changed", current.get(serial, "Disconnected"), 0)
        self.device_list = devices
        self.device.blockSignals(True)
        self.device.clear()
        self.device.addItem("Select a device", "")
        for device in devices:
            if device.status == "device":
                self.device.addItem(device.model or device.serial, device.serial)
        index = self.device.findData(before)
        self.device.setCurrentIndex(index if before and index >= 0 else min(1, self.device.count() - 1))
        self.device.blockSignals(False)
        if before != self.serial():
            self.device_changed()
        self.render_devices()
        self.update_metrics()
        self.refresh_history()

    def render_devices(self):
        query = self.device_filter.text().casefold()
        rows = [(d.serial, d.provider, d.model, d.status) for d in self.device_list]
        self.fill(self.devices, [row for row in rows if query in " ".join(row).casefold()])

    def refresh_avds(self):
        self.submit("Discover virtual devices", self.android.avds, self.show_avds, category="Emulator")

    def show_avds(self, names):
        current = self.avd.currentText()
        self.avd.clear()
        self.avd.addItems(names)
        if current in names:
            self.avd.setCurrentText(current)
        self.update_metrics()

    def start_avd(self, cold):
        name = self.avd.currentText()
        if name:
            self.submit("Launch emulator process", partial(self.android.start, name, cold),
                        lambda _: self.status.setText("Emulator launch requested. Inspect the device to check boot status."),
                        category="Emulator")

    def stop_avd(self):
        if not self.serial().startswith("emulator-"):
            self.status.setText("Select an Android Studio emulator")
            return
        self.device_job("Stop emulator", lambda serial: self.android.adb(serial, "emu", "kill"),
                        lambda _: self.refresh_devices(), category="Emulator")

    def restart_avd(self):
        if self.serial().startswith("emulator-"):
            self.device_job("Restart Android", lambda serial: self.android.adb(serial, "reboot"), category="Emulator")
        else:
            self.status.setText("Select an Android Studio emulator")

    def snapshot(self, action):
        if not self.serial().startswith("emulator-"):
            self.status.setText("Select an Android Studio emulator")
            return
        name = self.ask("Emulator snapshot", "Snapshot name") if action != "list" else ""
        if action != "list" and not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", name):
            return
        if action == "load" and not self.confirm("Load snapshot", f"Replace the emulator's current state with {name}?"):
            return
        if action == "save" and not self.confirm("Save snapshot", f"Save {name}? An existing snapshot with this name may be replaced."):
            return
        def execute(serial):
            value = self.android.adb(serial, "emu", "avd", "snapshot", action, *([name] if name else []), timeout=60)
            if any(line.startswith("KO") for line in value.splitlines()):
                raise RuntimeError(value)
            return value
        self.device_job(f"{action.capitalize()} snapshot", execute, self.device_detail.setPlainText, category="Emulator")

    def create_avd(self):
        images = self.android.system_images()
        if not images:
            self.status.setText("Install a system image with Android Studio SDK Manager")
            return
        name = self.ask("Create virtual device", "Virtual device name")
        if not name:
            return
        image, accepted = QInputDialog.getItem(self, "Create virtual device", "Installed Android system image",
                                               images, editable=False)
        if accepted:
            self.submit("Create virtual device", partial(self.android.create_avd, name, image),
                        lambda _: self.refresh_avds(), category="Emulator")

    def delete_avd(self):
        name = self.avd.currentText()
        if name and self.confirm("Delete virtual device", f"Permanently delete {name} and its local virtual device data?"):
            self.submit("Delete virtual device", partial(self.android.delete_avd, name),
                        lambda _: self.refresh_avds(), category="Emulator")

    def inspect_device(self):
        def show(info):
            self.device_detail.setPlainText("\n\n".join(f"{key}\n{value}" for key, value in info.items()))
        self.device_job("Inspect device", self.android.info, show, category="ADB")

    def wireless(self, action):
        address = self.ask("Wireless debugging", "Address and port shown by Android", self.serial() if action == "disconnect" else "")
        if not address:
            return
        code = self.ask("Pair device", "Six-digit pairing code", secret=True) if action == "pair" else None
        if action == "pair" and not code:
            return
        self.submit(f"Wireless {action}", partial(self.android.wireless, action, address, code),
                    lambda _: self.refresh_devices(), category="Connection")

    def live_page(self, layout):
        self.live_screen = Screen()
        self.live_screen.gesture.connect(self.gesture)
        self.live_error = ""
        layout.addWidget(self.live_screen, 1)
        keys = {"Back": "BACK", "Home": "HOME", "Recent": "APP_SWITCH", "Volume −": "VOLUME_DOWN",
                "Volume +": "VOLUME_UP", "Power": "POWER", "Wake": "WAKEUP", "Sleep": "SLEEP"}
        self.row(layout, [(label, partial(self.key, code)) for label, code in keys.items()])
        self.row(layout, (("Enter text", self.send_text), ("Take screenshot", self.capture),
                          ("Full screen", self.toggle_fullscreen)))

    def toggle_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def preview(self):
        if self.pending_frame or not self.serial() or self.nav.currentRow() != self.pages.index("Live Control"):
            return
        self.pending_frame = True
        serial = self.serial()
        self.submit("Live frame", partial(self.android.frame, serial), partial(self.show_frame, serial),
                    quiet=True, live=True)

    def show_frame(self, serial, data, error):
        self.pending_frame = False
        if serial != self.serial():
            return
        if error:
            self.live_error = error
            self.live_screen.clear_preview("Preview unavailable. Waiting for the device to respond…")
        else:
            self.live_error = ""
            self.live_screen.frame(data)

    def gesture(self, start, end, duration):
        if start == end and duration < 450:
            arguments = ("tap", *start)
        else:
            arguments = ("swipe", *start, *end, duration)
        self.device_job("Touch input", lambda serial: self.android.shell(serial, "input", *arguments),
                        category="ADB", live=True)

    def key(self, code):
        self.device_job("Android key", lambda serial: self.android.shell(serial, "input", "keyevent", code),
                        category="ADB", live=True)

    def send_text(self):
        value = self.ask("Android text input", "Printable ASCII text")
        if value:
            if len(value) > 500 or not value.isascii() or not value.isprintable():
                self.status.setText("Enter up to 500 printable ASCII characters")
                return
            self.device_job("Android text input", lambda serial: self.android.shell(
                serial, "input", "text", value.replace(" ", "%s")), category="ADB", live=True)

    def apps_page(self, layout):
        self.app_scope = QComboBox()
        self.app_scope.addItems(("User apps", "System apps"))
        self.app_scope.currentIndexChanged.connect(self.refresh_packages)
        layout.addWidget(self.app_scope)
        self.app_filter = QLineEdit(placeholderText="Filter packages")
        self.app_filter.textChanged.connect(self.filter_packages)
        layout.addWidget(self.app_filter)
        self.packages = QListWidget()
        layout.addWidget(self.packages, 1)
        self.row(layout, (("Refresh", self.refresh_packages), ("Install APKs", self.install_apks),
                          ("Launch", partial(self.app_action, "launch")), ("Force stop", partial(self.app_action, "stop")),
                          ("Inspect", partial(self.app_action, "inspect")), ("Clear data", partial(self.app_action, "clear")),
                          ("Uninstall", partial(self.app_action, "uninstall"))))
        self.app_detail = self.output(layout)

    def refresh_packages(self):
        self.packages.clear()
        scope = self.app_scope.currentIndex()
        self.device_job("List packages", lambda serial: self.android.packages(serial, bool(scope)),
                        lambda packages: self.show_packages(scope, packages), category="Applications")

    def show_packages(self, scope, packages):
        if scope == self.app_scope.currentIndex():
            self.packages.clear()
            self.packages.addItems(packages)
            self.filter_packages(self.app_filter.text())

    def filter_packages(self, query):
        for index in range(self.packages.count()):
            item = self.packages.item(index)
            item.setHidden(query.casefold() not in item.text().casefold())
            if item.isHidden():
                item.setSelected(False)

    def install_apks(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Choose base APK and optional split APKs", filter="Android APK (*.apk)")
        if not paths:
            return
        if not self.confirm("Install APK", f"Install or update the selected app using {len(paths)} APK file(s)?"):
            return
        action = "install" if len(paths) == 1 else "install-multiple"
        self.device_job("Install APK", lambda serial: self.android.adb(serial, action, "-r", *paths, timeout=180),
                        lambda _: self.refresh_packages(), category="Applications")

    def app_action(self, action):
        item = self.packages.currentItem()
        if not item or item.isHidden():
            self.status.setText("Select an application")
            return
        package = item.text()
        if action == "uninstall" and self.app_scope.currentIndex():
            self.status.setText("Uninstall is available for user apps")
            return
        if action in {"clear", "uninstall"} and not self.confirm("Confirm application change", f"{action.capitalize()} {package}?"):
            return
        self.device_job(f"{action.capitalize()} application",
                        lambda serial: self.android.package_action(serial, package, action),
                        self.app_detail.setPlainText if action == "inspect" else lambda _: self.refresh_packages(),
                        category="Applications")

    def inspector_page(self, layout):
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(("Class", "Resource ID", "Text", "Description", "Bounds", "Clickable", "Enabled"))
        layout.addWidget(self.tree, 1)
        self.tree_query = QLineEdit(placeholderText="Find an element by text or resource ID")
        self.tree_query.returnPressed.connect(self.find_element)
        layout.addWidget(self.tree_query)
        self.row(layout, (("Refresh hierarchy", self.inspect_ui), ("Find", self.find_element), ("Export XML", self.export_xml)))
        self.last_xml = ""

    def inspect_ui(self):
        def load(serial):
            raw = self.android.hierarchy(serial)
            return raw, ElementTree.fromstring(raw)
        self.device_job("Read UI hierarchy", load, self.render_tree, category="ADB")

    def render_tree(self, result):
        self.last_xml, root = result
        self.tree.clear()
        fields = ("class", "resource-id", "text", "content-desc", "bounds", "clickable", "enabled")
        stack = [(self.tree.invisibleRootItem(), root)]
        while stack:
            parent, element = stack.pop()
            for child in element:
                item = QTreeWidgetItem(parent, [child.get(key, "") for key in fields])
                stack.append((item, child))
        self.tree.expandToDepth(1)

    def find_element(self):
        query = self.tree_query.text().strip()
        if not query:
            return
        flags = Qt.MatchFlag.MatchContains | Qt.MatchFlag.MatchRecursive
        for column in (2, 1, 3, 0):
            if matches := self.tree.findItems(query, flags, column):
                self.tree.setCurrentItem(matches[0])
                self.tree.scrollToItem(matches[0])
                return
        self.status.setText("No matching element")

    def export_xml(self):
        if self.last_xml:
            self.export_text("Export hierarchy", "Hierarchy XML (*.xml)", self.last_xml)

    def automation_page(self, layout):
        self.workflow_list = QComboBox()
        self.workflow_list.currentTextChanged.connect(self.load_workflow)
        layout.addWidget(self.workflow_list)
        self.workflow_name = QLineEdit(placeholderText="Workflow name")
        self.test_package = QLineEdit(placeholderText="Package name of your authorized test app")
        layout.addWidget(self.workflow_name)
        layout.addWidget(self.test_package)
        self.steps = QPlainTextEdit()
        self.steps.setPlaceholderText('[{"action":"launch"},{"action":"wait","value":1},{"action":"screenshot"}]')
        layout.addWidget(self.steps, 1)
        self.row(layout, (("New", self.new_workflow), ("Save", self.save_workflow), ("Delete", self.delete_workflow),
                          ("Import", self.import_workflow), ("Export", self.export_workflow), ("Run", self.run_workflow),
                          ("Cancel", self.cancel_workflow)))

    def refresh_workflows(self):
        name = self.workflow_name.text().strip()
        self.workflow_list.blockSignals(True)
        self.workflow_list.clear()
        self.workflow_list.addItem("")
        self.workflow_list.addItems(self.store.workflows())
        self.workflow_list.setCurrentText(name if name in self.store.workflows() else "")
        self.workflow_list.blockSignals(False)

    def new_workflow(self):
        self.workflow_list.setCurrentIndex(0)
        self.workflow_name.clear()
        self.steps.clear()

    def load_workflow(self, name):
        if name:
            self.workflow_name.setText(name)
            self.steps.setPlainText(json.dumps(self.store.workflows()[name], indent=2))

    def workflow_steps(self):
        try:
            return workflow.validate(json.loads(self.steps.toPlainText()))
        except ValueError as exc:
            self.status.setText(str(exc))
            return None

    def save_workflow(self):
        name = self.workflow_name.text().strip()
        steps = self.workflow_steps()
        if not name or steps is None:
            return
        if name in self.store.workflows() and self.workflow_list.currentText() != name:
            if not self.confirm("Replace workflow", f"Replace saved workflow {name}?"):
                return
        self.store.save_workflow(name, steps)
        self.refresh_workflows()
        self.status.setText("Workflow saved")

    def delete_workflow(self):
        name = self.workflow_list.currentText()
        if name and self.confirm("Delete workflow", f"Delete {name}?"):
            self.store.delete_workflow(name)
            self.new_workflow()
            self.refresh_workflows()

    def import_workflow(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import workflow", filter="Workflow JSON (*.json)")
        if path:
            try:
                with open(path, encoding="utf-8") as src:
                    raw = src.read(100_001)
                if len(raw) > 100_000:
                    raise ValueError("Workflow file exceeds 100,000 characters")
                steps = workflow.validate(json.loads(raw))
            except (OSError, ValueError) as exc:
                self.status.setText(str(exc))
                return
            self.new_workflow()
            self.workflow_name.setText(Path(path).stem)
            self.steps.setPlainText(json.dumps(steps, indent=2))

    def export_workflow(self):
        if steps := self.workflow_steps():
            self.export_text("Export workflow", "Workflow JSON (*.json)", json.dumps(steps, indent=2))

    def run_workflow(self):
        steps = self.workflow_steps()
        package = self.test_package.text().strip()
        serial = self.serial()
        if not steps or not package or not serial or self.workflow_event is not None:
            if steps:
                self.status.setText("Select a device and test package. Only one workflow can run at a time.")
            return
        if not self.confirm("Run authorized test", f"Run {len(steps)} steps against {package} on {serial}?"):
            return
        cancel = threading.Event()
        self.workflow_event = cancel
        self.submit("Run test workflow", lambda: workflow.run(self.android, serial, package, steps, cancel,
                                                              lambda: self.save_capture(serial)),
                    lambda result: self.status.setText(result), category="Automation", serial=serial, cancel=cancel)

    def cancel_workflow(self):
        if self.workflow_event:
            self.workflow_event.set()

    def files_page(self, layout):
        self.remote_path = QLineEdit("/sdcard")
        self.remote_path.returnPressed.connect(self.refresh_files)
        self.remote_path.textChanged.connect(lambda: self.files.clear())
        layout.addWidget(self.remote_path)
        self.files = QListWidget()
        self.files.itemDoubleClicked.connect(self.enter_folder)
        layout.addWidget(self.files, 1)
        self.row(layout, (("Refresh", self.refresh_files), ("Up", self.up_folder), ("Create folder", self.mkdir_remote),
                          ("Upload", self.upload), ("Download", self.download), ("Rename", self.rename_remote),
                          ("Delete file", self.delete_remote)))

    def remote(self, name=""):
        return shared_path(self.remote_path.text().rstrip("/") + ("/" + name if name else ""))

    def refresh_files(self):
        try:
            path = self.remote()
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.device_job("Browse storage", lambda serial: self.android.shell(serial, "ls", "-1Ap", path),
                        lambda result: self.show_files(path, result), category="File transfer")

    def show_files(self, path, result):
        if self.remote_path.text().rstrip("/") == path:
            self.files.clear()
            self.files.addItems(result.splitlines())

    def enter_folder(self, item):
        if item.text().endswith("/"):
            name = item.text().rstrip("/")
            try:
                self.remote_path.setText(self.remote(name))
            except ValueError as exc:
                self.status.setText(str(exc))
                return
            self.refresh_files()

    def up_folder(self):
        path = self.remote_path.text().rstrip("/")
        if path.startswith("/sdcard/"):
            self.remote_path.setText(path.rsplit("/", 1)[0])
            self.refresh_files()

    def selected_remote(self):
        item = self.files.currentItem()
        if item:
            try:
                return self.remote(item.text().rstrip("/"))
            except ValueError as exc:
                self.status.setText(str(exc))
        return None

    def remote_name(self, purpose):
        name = self.ask(purpose, "Name")
        if name and ("/" in name or name in {".", ".."} or any(ord(c) < 32 for c in name)):
            self.status.setText("Enter a single valid name")
            return ""
        return name

    def file_action(self, name, arguments):
        self.device_job(name, lambda serial: self.android.shell(serial, *arguments, timeout=60),
                        lambda _: self.refresh_files(), category="File transfer")

    def mkdir_remote(self):
        if name := self.remote_name("Create folder"):
            try:
                target = self.remote(name)
            except ValueError as exc:
                self.status.setText(str(exc))
                return
            self.file_action("Create folder", ("mkdir", target))

    def upload(self):
        path, _ = QFileDialog.getOpenFileName(self, "Upload file")
        if path and self.confirm("Upload file", "Upload this file? A file with the same name may be overwritten."):
            try:
                target = self.remote(Path(path).name)
            except ValueError as exc:
                self.status.setText(str(exc))
                return
            self.device_job("Upload file", lambda serial: self.android.adb(serial, "push", path, target, timeout=180),
                            lambda _: self.refresh_files(), category="File transfer")

    def download(self):
        item = self.files.currentItem()
        if not item or item.text().endswith("/"):
            return
        source = self.selected_remote()
        if not source:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Download file", item.text())
        if path:
            self.device_job("Download file", lambda serial: self.android.adb(serial, "pull", source, path, timeout=180),
                            category="File transfer")

    def rename_remote(self):
        source = self.selected_remote()
        if source and (name := self.remote_name("Rename file or folder")):
            self.file_action("Rename file or folder", ("mv", "-n", source, self.remote(name)))

    def delete_remote(self):
        item = self.files.currentItem()
        if item and not item.text().endswith("/") and self.confirm("Delete device file", f"Delete {item.text()}?"):
            if source := self.selected_remote():
                self.file_action("Delete file", ("rm", source))

    def screenshots_page(self, layout):
        self.screenshots = self.table(layout, ("File", "Resolution", "Bytes", "Modified"))
        self.shot_filter = QLineEdit(placeholderText="Filter screenshots")
        self.shot_filter.textChanged.connect(self.refresh_artifacts)
        layout.addWidget(self.shot_filter)
        self.row(layout, (("Capture", self.capture), ("Open", partial(self.artifact_action, "shot", "open")),
                          ("Copy image", partial(self.artifact_action, "shot", "copy")),
                          ("Rename", partial(self.artifact_action, "shot", "rename")),
                          ("Delete", partial(self.artifact_action, "shot", "delete")),
                          ("Open folder", lambda: self.open_path(self.root / "screenshots"))))

    def recordings_page(self, layout):
        self.recordings = self.table(layout, ("File", "Bytes", "Modified"))
        self.record_quality = QComboBox()
        self.record_quality.addItems(("4 Mbps", "8 Mbps", "12 Mbps"))
        layout.addWidget(self.record_quality)
        self.row(layout, (("Start recording", self.start_recording), ("Stop recording", self.stop_recording),
                          ("Play", partial(self.artifact_action, "record", "open")),
                          ("Rename", partial(self.artifact_action, "record", "rename")),
                          ("Delete", partial(self.artifact_action, "record", "delete")),
                          ("Open folder", lambda: self.open_path(self.root / "recordings"))))

    def save_capture(self, serial):
        image = self.android.frame(serial)
        if QImage.fromData(image, "PNG").isNull():
            raise RuntimeError("ADB did not return a valid PNG")
        path = self.root / "screenshots" / f"{self.artifact_stem(serial)}.png"
        with path.open("xb") as handle:
            handle.write(image)
        return path

    def artifact_stem(self, serial):
        safe_serial = re.sub(r"[^\w.-]", "_", serial)
        return f"{time.strftime('%Y%m%d-%H%M%S')}-{safe_serial}-{uuid4().hex[:8]}"

    def capture(self):
        self.device_job("Capture screenshot", self.save_capture, lambda _: self.refresh_artifacts(), category="Screen")

    def start_recording(self):
        if self.record_event or not self.serial():
            self.status.setText("Select a device. Only one screen recording can run at a time.")
            return
        serial = self.serial()
        bitrate = int(self.record_quality.currentText().split()[0]) * 1_000_000
        self.record_event = threading.Event()
        self.submit("Record screen", partial(self.record_screen, serial, bitrate, self.record_event),
                    category="Screen", serial=serial, cancel=self.record_event)

    def stop_recording(self):
        if self.record_event:
            self.record_event.set()
            self.status.setText("Finishing recording…")

    def record_screen(self, serial, bitrate, cancel):
        # Start a device-side process with a unique output and interrupt only that PID.
        stem = self.artifact_stem(serial)
        remote = f"/data/local/tmp/{stem}.mp4"
        logfile = f"/data/local/tmp/{stem}.log"
        remote_command = f"screenrecord --time-limit 120 --bit-rate {bitrate} {remote} >{logfile} 2>&1 </dev/null & echo $!"
        pid = self.android.adb(serial, "shell", remote_command).strip()
        if not pid.isdecimal():
            raise RuntimeError("Could not identify the Android recording process")
        local = self.root / "recordings" / f"{stem}.mp4"
        staging = local.with_suffix(".partial")
        deadline = time.monotonic() + 125
        try:
            while time.monotonic() < deadline:
                try:
                    self.android.shell(serial, "kill", "-0", pid, timeout=4)
                except RuntimeError:
                    break
                if cancel.wait(1):
                    try:
                        self.android.shell(serial, "kill", "-2", pid, timeout=4)
                    except RuntimeError:
                        pass
                    deadline = min(deadline, time.monotonic() + 8)
                    while time.monotonic() < deadline:
                        time.sleep(0.25)
                        try:
                            self.android.shell(serial, "kill", "-0", pid, timeout=4)
                        except RuntimeError:
                            break
                    else:
                        raise TimeoutError("Android did not finalize the recording after stop")
                    break
            else:
                raise TimeoutError("Android screen recording exceeded its time limit")
            self.android.adb(serial, "pull", remote, str(staging), timeout=45)
            with staging.open("rb") as handle:
                if handle.read(8)[4:] != b"ftyp":
                    raise RuntimeError("The device did not produce an MP4 recording")
            staging.rename(local)
        finally:
            staging.unlink(missing_ok=True)
            try:
                self.android.shell(serial, "rm", "-f", remote, logfile, timeout=5)
            except Exception:
                pass
        return local

    def refresh_artifacts(self):
        from PySide6.QtGui import QImageReader

        query = self.shot_filter.text().casefold()
        rows = []
        for path in sorted((self.root / "screenshots").glob("*.png"), reverse=True):
            if query in path.name.casefold():
                size = QImageReader(str(path)).size()
                rows.append((path.name, f"{size.width()} × {size.height()}", path.stat().st_size,
                             time.strftime("%Y-%m-%d %H:%M", time.localtime(path.stat().st_mtime))))
        self.fill(self.screenshots, rows)
        self.fill(self.recordings, [(path.name, path.stat().st_size,
                                    time.strftime("%Y-%m-%d %H:%M", time.localtime(path.stat().st_mtime)))
                                   for path in sorted((self.root / "recordings").glob("*.mp4"), reverse=True)])

    def artifact_action(self, kind, action):
        table, folder = (self.screenshots, "screenshots") if kind == "shot" else (self.recordings, "recordings")
        if table.currentRow() < 0:
            self.status.setText("Select an item")
            return
        path = self.root / folder / table.item(table.currentRow(), 0).text()
        try:
            if action == "open":
                self.open_path(path)
            elif action == "copy":
                image = QImage(str(path))
                if image.isNull():
                    raise ValueError("Could not read the screenshot")
                QApplication.clipboard().setImage(image)
            elif action == "delete" and self.confirm("Delete local file", f"Delete {path.name}?"):
                path.unlink()
            elif action == "rename" and (name := self.remote_name("Rename local file")):
                if any(character in name for character in '\\:*?"<>|'):
                    raise ValueError("Name contains characters unsupported by Windows")
                target = path.with_name(name + path.suffix)
                if target.exists():
                    raise ValueError("A file with this name already exists")
                path.rename(target)
        except (OSError, ValueError) as exc:
            self.status.setText(str(exc))
        self.refresh_artifacts()

    def open_path(self, path):
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            self.status.setText("No desktop application could open this path")

    def tasks_page(self, layout):
        self.tasks = self.table(layout, ("Time", "Category", "Device", "Operation", "Status", "Seconds"))
        self.row(layout, (("Cancel selected task", self.cancel_task),))

    def cancel_task(self):
        if self.tasks.currentRow() < 0:
            return
        key = self.tasks.item(self.tasks.currentRow(), 0).data(Qt.ItemDataRole.UserRole)
        if key in self.jobs and (cancel := self.jobs[key][3]):
            cancel.set()
            self.status.setText("Cancellation requested")
        else:
            self.status.setText("Select a running recording or automation task to cancel")

    def monitor_page(self, layout):
        self.health = QLabel()
        self.health.setWordWrap(True)
        layout.addWidget(self.health)
        self.monitor = self.table(layout, ("Time", "Host CPU", "Host memory", "Host disk", "Controller RAM"))
        self.samples = []

    def update_metrics(self):
        usage = shutil.disk_usage(self.root)
        disk = f"{100 * usage.used / usage.total:.1f}%"
        if psutil:
            cpu = f"{psutil.cpu_percent():.1f}%"
            memory = f"{psutil.virtual_memory().percent:.1f}%"
            ram = f"{psutil.Process().memory_info().rss // (1024 * 1024)} MiB"
        else:
            cpu = f"{os.getloadavg()[0]:.2f} load" if hasattr(os, "getloadavg") else "Unavailable"
            memory = ram = "Unavailable"
        self.samples.append((time.strftime("%H:%M:%S"), cpu, memory, disk, ram))
        self.samples = self.samples[-60:]
        if self.nav.currentRow() == self.pages.index("Monitoring"):
            self.fill(self.monitor, self.samples[::-1])
        online = sum(d.status == "device" for d in self.device_list)
        self.health.setText(f"Host CPU {cpu}  ·  Memory {memory}  ·  Disk {disk}  ·  Controller RAM {ram}")
        active = sum(not item[4] for item in self.jobs.values())
        self.summary.setText(f"{online} authorized  ·  {len(self.device_list) - online} offline or unauthorized  ·  "
                             f"{self.avd.count()} virtual devices  ·  {active} background jobs\n{self.health.text()}")

    def logs_page(self, layout):
        self.log_query = QLineEdit(placeholderText="Filter activity by date, category, device or result")
        self.log_query.textChanged.connect(lambda: self.refresh_history())
        layout.addWidget(self.log_query)
        self.log = self.table(layout, ("Time", "Category", "Device", "Operation", "Result", "Seconds"))
        self.row(layout, (("Export log", self.export_log), ("Copy log", self.copy_log),
                          ("Clear history", self.clear_log), ("Open data folder", lambda: self.open_path(self.root))))

    def refresh_history(self):
        history = self.store.history()
        self.fill(self.recent, history[:10])
        entries = [(key, ("Now", "", serial, name, "Running or queued", ""))
                   for key, (_, name, serial, _, live) in self.jobs.items() if not live and name != "ADB discovery"]
        self.fill(self.tasks, [row for _, row in entries] + history[:500])
        self.tasks.setSortingEnabled(False)
        for key, row in entries:
            # The table may have an active sort column from its previous contents.
            for row_index in range(self.tasks.rowCount()):
                item = self.tasks.item(row_index, 0)
                if item.text() == "Now" and self.tasks.item(row_index, 2).text() == row[2] and self.tasks.item(row_index, 3).text() == row[3] and item.data(Qt.ItemDataRole.UserRole) is None:
                    item.setData(Qt.ItemDataRole.UserRole, key)
                    break
        self.tasks.setSortingEnabled(True)
        query = self.log_query.text().casefold()
        visible = [row for row in history if query in " ".join(map(str, row)).casefold()]
        self.fill(self.log, visible[:1000])
        self.current_log = "\n".join("\t".join(map(str, row)) for row in visible)

    def export_log(self):
        self.export_text("Export activity", "Text (*.txt)", self.current_log)

    def copy_log(self):
        QApplication.clipboard().setText(self.current_log)

    def clear_log(self):
        if self.confirm("Clear history", "Delete locally stored activity and task history?"):
            self.store.clear_history()
            self.refresh_history()

    def export_text(self, title, file_filter, text):
        path, _ = QFileDialog.getSaveFileName(self, title, filter=file_filter)
        if path:
            try:
                Path(path).write_text(text, encoding="utf-8")
            except OSError as exc:
                self.status.setText(str(exc))

    def settings_page(self, layout):
        self.theme = QComboBox()
        self.theme.addItems(("System", "Dark", "Light"))
        self.theme.setCurrentText(self.settings.get("theme", "System"))
        self.start_page = QComboBox()
        self.start_page.addItems(self.pages)
        self.font_size = QSpinBox(minimum=9, maximum=24, value=self.settings.get("font_size", 13))
        self.refresh_interval = QSpinBox(minimum=2, maximum=120, value=self.settings.get("refresh", 8))
        for title, control in (("Theme", self.theme), ("Startup page", self.start_page),
                               ("Font size", self.font_size), ("Device refresh interval in seconds", self.refresh_interval)):
            layout.addWidget(QLabel(title))
            layout.addWidget(control)
        self.sdk_info = QLabel()
        self.sdk_info.setWordWrap(True)
        layout.addWidget(self.sdk_info)
        self.show_sdk()
        self.row(layout, (("Save and apply", self.save_settings), ("Reset controls", self.reset_settings),
                          ("Rediscover SDK", self.rediscover), ("Validate ADB", self.validate_adb)))
        layout.addStretch()

    def show_sdk(self):
        sdk = self.android.sdk
        self.sdk_info.setText(f"ADB  ·  {sdk.adb or 'Unavailable'}\n"
                              f"Emulator  ·  {sdk.emulator or 'Unavailable'}\n"
                              f"AVD manager  ·  {sdk.avdmanager or 'Unavailable'}\n"
                              f"LDPlayer  ·  {self.ldplayer.executable or 'Unavailable'}\nData  ·  {self.root}")

    def rediscover(self):
        self.android.sdk = SDK.discover()
        self.show_sdk()
        self.refresh_avds()
        self.refresh_ldplayer()
        self.refresh_devices()

    def validate_adb(self):
        from .android import command

        self.submit("Validate ADB", lambda: command(self.android.sdk.adb, "version"),
                    lambda output: self.status.setText(output.splitlines()[0]), category="ADB")

    def reset_settings(self):
        self.theme.setCurrentText("System")
        self.start_page.setCurrentText("Dashboard")
        self.font_size.setValue(13)
        self.refresh_interval.setValue(8)

    def apply_theme(self):
        choice = self.settings.get("theme", "System")
        dark = choice == "Dark" or (choice == "System" and
                QApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark)
        self.setStyleSheet(style(dark) + f" QWidget {{ font-size: {self.settings.get('font_size', 13)}px; }}")

    def save_settings(self):
        self.settings.update(theme=self.theme.currentText(), start_page=self.start_page.currentText(),
                             font_size=self.font_size.value(), refresh=self.refresh_interval.value())
        self.store.save(self.settings)
        self.apply_theme()
        self.watch.setInterval(self.refresh_interval.value() * 1000)
        self.status.setText("Settings saved")

    def about_page(self, layout):
        label = QLabel("Shadow Android Controller 0.1\n\n"
                       "A local desktop console for ADB-authorized devices and Android Studio emulators. "
                       "Automation runs against applications you own or have permission to test.")
        label.setWordWrap(True)
        layout.addWidget(label)
        layout.addStretch()

    def closeEvent(self, event):
        if not self.closing:
            self.closing = True
            for timer in (self.watch, self.frames, self.metrics):
                timer.stop()
            for _, _, _, cancel, _ in self.jobs.values():
                if cancel:
                    cancel.set()
            self.store.save({"geometry": bytes(self.saveGeometry().toBase64()).decode("ascii")})
            self.pool.clear()
            self.live_pool.clear()
        if self.pool.activeThreadCount() or self.live_pool.activeThreadCount():
            event.ignore()
            self.setEnabled(False)
            self.status.setText("Waiting for device operations to finish…")
            QTimer.singleShot(250, self.close)
        else:
            event.accept()
