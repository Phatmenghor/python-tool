import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PYTEST_QT_API", "pyside6")

import pytest

from app.config import Config, Settings


@pytest.fixture
def config(tmp_path):
    config = Config(tmp_path / "config" / "config.json")
    config.save(Settings(output_folder=str(tmp_path / "output")))
    return config


@pytest.fixture
def window(qtbot, config):
    from app.main_window import MainWindow

    window = MainWindow(config)
    qtbot.addWidget(window)
    return window
