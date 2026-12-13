from dataclasses import replace

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QColorDialog, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QSpinBox, QVBoxLayout, QWidget,
)

from ..config import ENGINES, FONTS, MODELS, VOICES, Style
from ..theme import button, muted

SAMPLE = "សូមស្វាគមន៍មកកាន់កម្មវិធីបកប្រែ Shadow"
VOICE_NAMES = ["Sreymom · Female", "Piseth · Male"]


class StylePreview(QWidget):
    def __init__(self, style):
        super().__init__()
        self.style = style
        self.setMinimumHeight(125)
        self.setAccessibleName("Khmer subtitle style preview")

    def paintEvent(self, _event):
        style = self.style
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor("#202734"))
        font = QFont()
        font.setFamilies([style.font, *FONTS])
        font.setPixelSize(max(13, round(style.size * 0.56)))
        metrics = QFontMetricsF(font)
        available = max(1, self.width() - 24)
        if metrics.horizontalAdvance(SAMPLE) > available:
            font.setPixelSize(max(10, round(font.pixelSize() * available / metrics.horizontalAdvance(SAMPLE))))
            metrics = QFontMetricsF(font)
        text = QPainterPath()
        y = max(metrics.ascent() + 8, self.height() - 18 - min(70, style.margin / 3))
        text.addText((self.width() - metrics.horizontalAdvance(SAMPLE)) / 2, y, font, SAMPLE)
        if style.shadow:
            painter.fillPath(text.translated(style.shadow / 2, style.shadow / 2), QColor("#101010"))
        if style.outline:
            painter.strokePath(text, QPen(QColor("#121417"), style.outline / 2,
                                         Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.fillPath(text, QColor(style.color))


def combo(items, current):
    control = QComboBox()
    control.addItems(items)
    control.setCurrentText(current)
    return control


def spin(value, low, high):
    control = QSpinBox()
    control.setRange(low, high)
    control.setValue(value)
    return control


class SettingsDialog(QDialog):
    def __init__(self, settings, api_key="", parent=None):
        super().__init__(parent)
        self.settings = replace(settings)
        self.api_key = api_key
        self.setWindowTitle("Translator settings & subtitle preview")
        self.setMinimumWidth(550)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.model = combo(MODELS, settings.model)
        self.engine = combo(ENGINES, settings.engine)
        self.endpoint = QLineEdit(settings.endpoint)
        self.llm_model = QLineEdit(settings.llm_model)
        self.key = QLineEdit(api_key)
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText("Session only, or set SHADOW_TRANSLATOR_API_KEY")
        self.voice = combo(VOICE_NAMES, VOICE_NAMES[VOICES.index(settings.voice)])
        self.font = combo(FONTS, settings.style.font)
        self.font.setEditable(True)
        self.font.setCurrentText(settings.style.font)
        self.size = spin(settings.style.size, 12, 120)
        self.outline = spin(settings.style.outline, 0, 12)
        self.shadow = spin(settings.style.shadow, 0, 12)
        self.margin = spin(settings.style.margin, 0, 300)
        self.color = settings.style.color
        self.color_label = QLabel(self.color)
        color_row = QHBoxLayout()
        color_row.addWidget(self.color_label)
        color_row.addWidget(button("Choose color…", self.choose_color))
        color_row.addStretch()
        for name, widget in (
            ("Whisper model", self.model), ("Translation provider", self.engine), ("API base URL", self.endpoint),
            ("LLM model ID", self.llm_model), ("API key", self.key), ("Khmer voice", self.voice),
            ("Font family", self.font), ("Font size", self.size), ("Text color", color_row),
            ("Outline thickness", self.outline), ("Shadow thickness", self.shadow), ("Bottom margin", self.margin),
        ):
            form.addRow(name, widget)
        self.engine.currentIndexChanged.connect(self.update_provider)
        self.update_provider()
        layout.addLayout(form)
        layout.addWidget(muted("Subtitle preview · Khmer"))
        self.preview = StylePreview(settings.style)
        layout.addWidget(self.preview)
        self.font.currentTextChanged.connect(self.refresh)
        for control in (self.size, self.outline, self.shadow, self.margin):
            control.valueChanged.connect(self.refresh)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def update_provider(self, *_):
        enabled = self.engine.currentIndex() == 1
        for control in (self.endpoint, self.llm_model, self.key):
            control.setEnabled(enabled)

    def current_style(self):
        return Style(self.font.currentText().strip(), self.size.value(), self.color, self.outline.value(),
                     self.shadow.value(), self.margin.value())

    def refresh(self, *_):
        self.preview.style = self.current_style()
        self.preview.update()

    def choose_color(self):
        color = QColorDialog.getColor(QColor(self.color), self, "Khmer subtitle text color")
        if color.isValid():
            self.color = color.name().upper()
            self.color_label.setText(self.color)
            self.refresh()

    def accept(self):
        style = self.current_style()
        try:
            style.validate()
            if self.engine.currentIndex() == 1 and not (self.endpoint.text().strip() and self.llm_model.text().strip()):
                raise ValueError("Enter an API base URL and LLM model ID.")
        except ValueError as error:
            QMessageBox.warning(self, "Check settings", str(error))
            return
        self.settings = replace(self.settings, model=self.model.currentText(), engine=self.engine.currentText(),
                                endpoint=self.endpoint.text().strip(), llm_model=self.llm_model.text().strip(),
                                voice=VOICES[self.voice.currentIndex()], style=style)
        self.api_key = self.key.text().strip()
        super().accept()
