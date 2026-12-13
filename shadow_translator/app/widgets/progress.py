"""Lightweight animations for progress reported by the worker."""
from PySide6.QtCore import QEasingCurve, QVariantAnimation
from PySide6.QtWidgets import QProgressBar, QStyle, QStyleOptionProgressBar, QStylePainter

STEPS = ("Prepare", "Transcribe", "Translate", "Export")


def step_index(stage):
    if stage == "Extracting Audio":
        return 0
    if stage.startswith("Transcribing"):
        return 1
    if stage.startswith("Translating"):
        return 2
    if stage in {"Rendering Video", "Synthesizing Voice"}:
        return 3
    return None


def format_elapsed(seconds):
    minutes, remaining = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02d}:{remaining:02d}" if hours else f"{minutes}:{remaining:02d}"


class SmoothProgress(QProgressBar):
    def __init__(self):
        super().__init__()
        self.display_value = 0.0
        self.animation = QVariantAnimation(self)
        self.animation.setDuration(180)
        self.animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.animation.valueChanged.connect(self.repaint_progress)
        self.setValue(0)

    def repaint_progress(self, value):
        self.display_value = value
        self.update()

    def setValue(self, value):
        if value == self.value():
            return
        self.animation.stop()
        super().setValue(value)
        if not self.isVisible() or value in (0, self.maximum()) or value < self.display_value:
            self.repaint_progress(float(value))
        else:
            self.animation.setStartValue(self.display_value)
            self.animation.setEndValue(float(value))
            self.animation.start()

    def paintEvent(self, _event):
        option = QStyleOptionProgressBar()
        self.initStyleOption(option)
        option.progress = round(self.display_value)
        painter = QStylePainter(self)
        painter.drawControl(QStyle.ControlElement.CE_ProgressBar, option)
