from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtCore import QByteArray, QBuffer, QIODevice

from app.android import Android, Device
from app.desktop import Window


def test_open_navigate_and_persist(qtbot, tmp_path, monkeypatch):
    for folder in ("recordings", "screenshots"):
        (tmp_path / folder).mkdir()
    monkeypatch.setattr(Android, "avds", lambda self: ["Local demo"])
    monkeypatch.setattr(Android, "devices", lambda self: [Device("emulator-5554", "device", "Test Android")])
    window = Window(tmp_path)
    qtbot.addWidget(window)
    window.show()
    qtbot.waitUntil(lambda: window.serial() == "emulator-5554")
    qtbot.waitUntil(lambda: window.avd.currentText() == "Local demo")
    assert window.devices.rowCount() == 1
    for index, name in enumerate(window.pages):
        window.nav.setCurrentRow(index)
        assert window.stack.currentIndex() == index, name
    window.theme.setCurrentText("Light")
    window.save_settings()
    assert window.store.settings()["theme"] == "Light"
    window.close()
    assert not window.isVisible()


def test_live_preview_uses_actual_frame_dimensions(qtbot):
    from app.desktop import Screen
    label = Screen()
    qtbot.addWidget(label)
    label.resize(600, 400)
    label.show()
    image = QImage(100, 200, QImage.Format.Format_RGB32)
    image.fill(QColor("purple"))
    data = QByteArray()
    output = QBuffer(data)
    output.open(QIODevice.OpenModeFlag.WriteOnly)
    assert image.save(output, "PNG")
    label.frame(bytes(data))
    with qtbot.waitSignal(label.gesture) as emitted:
        qtbot.mouseClick(label, Qt.MouseButton.LeftButton, pos=label.rect().center())
    assert abs(emitted.args[0][0] - 50) <= 1
    assert abs(emitted.args[0][1] - 100) <= 1
