from pathlib import Path
import pytest
from PySide6.QtGui import QFont, QTextLayout

from app.config import Settings
from app.fonts import register_fonts, resolve_font, subtitle_fonts
from app.widgets.settings_dialog import SAMPLES


def test_shared_fallback_and_preserved_choice(qapp):
    previous = qapp.property("workerFonts")
    try:
        qapp.setProperty("workerFonts", ["Noto Sans Khmer", "Noto Serif Khmer"])
        settings = Settings()
        settings.target_language = "km"
        settings.style.font = "Missing family"
        resolve_font(settings)
        assert settings.style.font == "Noto Sans Khmer"
        settings.style.font = "Noto Serif Khmer"
        resolve_font(settings)
        assert settings.style.font == "Noto Serif Khmer"
    finally:
        qapp.setProperty("workerFonts", previous)


def test_worker_fonts_shape_every_preview(qapp):
    project = Path(__file__).resolve().parents[2] / "shadow_translator_docker"
    if not (project / "data/desktop-fonts").exists():
        pytest.skip("Start the Docker worker to provision the desktop font cache")
    previous = qapp.property("workerFonts")
    try:
        register_fonts(project)
        font = QFont()
        font.setFamilies(subtitle_fonts())
        for sample in [*SAMPLES.values(), "Welcome to Shadow Translator"]:
            layout = QTextLayout(sample, font)
            layout.beginLayout()
            layout.createLine().setLineWidth(2000)
            layout.endLayout()
            runs = layout.glyphRuns()
            assert runs and all(0 not in run.glyphIndexes() for run in runs), sample
    finally:
        qapp.setProperty("workerFonts", previous)


def test_language_switch_selects_regional_fonts(qapp):
    previous = qapp.property("workerFonts")
    try:
        qapp.setProperty("workerFonts", ["Noto Sans Khmer", "Noto Sans CJK JP",
                                        "Noto Serif Khmer", "Noto Serif CJK JP", "Noto Sans Thai"])
        settings = Settings()
        settings.target_language = "ja"
        for source, expected in [("Noto Sans Khmer", "Noto Sans CJK JP"),
                                 ("Noto Serif Khmer", "Noto Serif CJK JP"),
                                 ("Noto Sans Thai", "Noto Sans Thai")]:
            settings.style.font = source
            resolve_font(settings, "km")
            assert settings.style.font == expected
        assert subtitle_fonts("ja")[:2] == ["Noto Sans CJK JP", "Noto Serif CJK JP"]
    finally:
        qapp.setProperty("workerFonts", previous)
