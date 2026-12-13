import threading

import pytest

from app.android import Android, Device, SDK, parse_devices, shared_path
from app.ldplayer import LDPlayer
from app.store import Store
from app import workflow


def test_device_list_includes_unauthorized_and_model():
    assert parse_devices("List of devices attached\nemulator-5554 device model:Pixel_8\n"
                         "123456 unauthorized\nABC no permissions (missing rules)\n") == [
        Device("emulator-5554", "device", "Pixel 8"), Device("123456", "unauthorized", ""),
        Device("ABC", "no permissions", ""),
    ]


def test_command_validation_and_shell_escaping(monkeypatch):
    calls = []
    monkeypatch.setattr("app.android.command", lambda *args, **kwargs: calls.append(args))
    android = Android(SDK("adb", None, None))
    android.shell("emulator-5554", "input", "text", "this; echo 'test'")
    import shlex
    assert calls[0][:4] == ("adb", "-s", "emulator-5554", "shell")
    assert shlex.split(calls[0][4]) == ["input", "text", "this; echo 'test'"]
    with pytest.raises(ValueError):
        android.adb("serial;external", "version")


@pytest.mark.parametrize("path", ["/data/data", "/sdcard/../data", "/sdcard/a\nname", "/sdcard2"])
def test_shared_path_rejects_out_of_scope(path):
    with pytest.raises(ValueError):
        shared_path(path)


def test_sqlite_settings_history_and_workflow_persist(tmp_path):
    path = tmp_path / "test.sqlite"
    store = Store(path)
    store.save({"theme": "Dark"})
    store.save({"refresh": 3})
    store.record("ADB", "emulator-5554", "Inspect device", "Completed", 0.3)
    store.save_workflow("Demo", [{"action": "launch"}])
    reopened = Store(path)
    assert reopened.settings() == {"theme": "Dark", "refresh": 3}
    assert reopened.history()[0][1:] == ("ADB", "emulator-5554", "Inspect device", "Completed", 0.3)
    assert reopened.workflows() == {"Demo": [{"action": "launch"}]}
    reopened.delete_workflow("Demo")
    assert not store.workflows()


@pytest.mark.parametrize("steps", [[], [{"action": []}], [{"action": "wait", "value": True}],
                                    [{"action": "tap", "value": [1, -2]}], [{"action": "exec"}]])
def test_workflow_rejects_invalid_steps(steps):
    with pytest.raises(ValueError):
        workflow.validate(steps)


def test_workflow_cancel_and_foreground_validation():
    class DeviceAPI:
        def hierarchy(self, serial):
            return '<hierarchy><node package="other.app" focused="true"/></hierarchy>'

    cancel = threading.Event()
    steps = [{"action": "tap", "value": [1, 2]}]
    with pytest.raises(RuntimeError, match="foreground"):
        workflow.run(DeviceAPI(), "serial", "demo.app", steps, cancel, lambda: None)
    cancel.set()
    assert workflow.run(DeviceAPI(), "serial", "demo.app", steps, cancel, lambda: None).startswith("Cancelled")


def test_ldplayer_list_and_index_validation(monkeypatch):
    calls = []
    def fake_command(*args):
        calls.append(args)
        return '0,"Test instance",1,1,1,234,567'
    monkeypatch.setattr("app.ldplayer.command", fake_command)
    provider = LDPlayer("ldconsole.exe")
    assert provider.instances() == [(0, "Test instance", True)]
    provider.control("reboot", 0)
    assert calls[-1] == ("ldconsole.exe", "reboot", "--index", "0")
    with pytest.raises(ValueError):
        provider.control("quit", 1)


def test_workflow_rejects_coordinates_outside_the_test_application():
    class DeviceAPI:
        def hierarchy(self, serial):
            return '<hierarchy><node package="demo.app" bounds="[0,20][100,150]"/></hierarchy>'

    with pytest.raises(RuntimeError, match="window"):
        workflow.run(DeviceAPI(), "serial", "demo.app", [{"action": "swipe", "value": [2, 75, 2, 160]}],
                     threading.Event(), lambda: None)
