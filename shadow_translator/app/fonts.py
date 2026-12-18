"""Register Docker's subtitle fonts privately for this application."""
import os
from pathlib import Path

from PySide6.QtGui import QFontDatabase, QGuiApplication

from .config import FONTS


def register_fonts(project):
    if not project:
        return
    # Inside Linux, Qt and FFmpeg already share the system font database.
    portable = os.getenv("SHADOW_PORTABLE") == "1"
    names = set(QFontDatabase.families()) if portable else set()
    paths = [] if portable else sorted((Path(project) / "data/desktop-fonts").glob("Noto*"))
    for path in paths:
        if path.suffix.lower() not in {".ttf", ".ttc", ".otf"}:
            continue
        index = QFontDatabase.addApplicationFont(str(path))
        if index < 0:
            raise RuntimeError(f"Cannot load subtitle font {path.name}")
        names.update(QFontDatabase.applicationFontFamilies(index))
    required = {"Noto Sans Khmer", "Noto Sans", "Noto Sans Thai",
                "Noto Sans CJK SC", "Noto Sans CJK JP", "Noto Sans CJK KR"}
    if required - names:
        raise RuntimeError(f"Run the Docker launcher to install fonts {sorted(required - names)}")
    choices = sorted(names)
    QGuiApplication.instance().setProperty("workerFonts", choices)
    print(f"Qt registered {len(choices)} font families", flush=True)


def default_font(language):
    return {"km": "Noto Sans Khmer", "th": "Noto Sans Thai",
            "zh": "Noto Sans CJK SC", "ja": "Noto Sans CJK JP",
            "ko": "Noto Sans CJK KR"}.get(language, "Noto Sans")


def subtitle_fonts(language="km"):
    shared = QGuiApplication.instance().property("workerFonts")
    if shared:
        preferred = default_font(language)
        priority = [preferred, preferred.replace("Sans", "Serif"), "Noto Sans",
                    "Noto Sans Khmer", "Noto Sans Thai", "Noto Sans CJK SC",
                    "Noto Sans CJK JP", "Noto Sans CJK KR"]
        return list(dict.fromkeys(f for f in [*priority, *shared] if f in shared))
    installed = set(QFontDatabase.families())
    return [f for f in FONTS if f in installed] or [QGuiApplication.font().family()]


def resolve_font(settings, previous_language=None):
    shared = QGuiApplication.instance().property("workerFonts")
    if not shared:
        return
    family = settings.style.font
    preferred = default_font(settings.target_language)
    if family not in shared:
        settings.style.font = preferred
    elif previous_language and previous_language != settings.target_language:
        old = default_font(previous_language)
        if family == old:
            settings.style.font = preferred
        elif family == old.replace("Sans", "Serif") and preferred.replace("Sans", "Serif") in shared:
            settings.style.font = preferred.replace("Sans", "Serif")
