"""Opt-in checks against an already booted, dedicated Android Studio test AVD."""
import os
from uuid import uuid4

import pytest

from app.android import Android, SDK


@pytest.fixture
def device():
    serial = os.environ.get("SHADOW_TEST_SERIAL")
    if not serial:
        pytest.skip("Set SHADOW_TEST_SERIAL to a booted Android Studio test emulator")
    assert serial.startswith("emulator-")
    android = Android(SDK.discover())
    assert any(item.serial == serial and item.status == "device" for item in android.devices())
    return android, serial


def test_live_emulator_status_frame_and_hierarchy(device):
    android, serial = device
    assert android.info(serial)["Boot completed"]
    assert android.frame(serial).startswith(b"\x89PNG\r\n\x1a\n")
    assert "<hierarchy" in android.hierarchy(serial)


def test_live_emulator_transfer_round_trip(device, tmp_path):
    android, serial = device
    source = tmp_path / "source.txt"
    destination = tmp_path / "destination.txt"
    source.write_bytes(b"Shadow Android Controller integration test\n")
    remote = f"/sdcard/shadow-test-{uuid4().hex}.txt"
    try:
        android.adb(serial, "push", str(source), remote)
        android.adb(serial, "pull", remote, str(destination))
        assert destination.read_bytes() == source.read_bytes()
    finally:
        android.shell(serial, "rm", "-f", remote)
