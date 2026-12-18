from dataclasses import replace

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen, QTextLayout, QTextOption
from PySide6.QtWidgets import (
    QColorDialog, QDialog, QDialogButtonBox, QGroupBox, QHBoxLayout, QLabel,
    QMessageBox, QScrollArea, QSpinBox, QVBoxLayout, QWidget,
)

from .selector import ReadableSelector
from .settings_layout import WrappingField, WrappingSelector, responsive_form
from ..docker_worker import DOCKER_PROJECT, docker_model_label
from ..fonts import subtitle_fonts
from ..config import ENGINES, MODELS, OFFLINE_ENGINE, OLLAMA_ENGINE, OLLAMA_ENDPOINT, Style
from ..theme import button
from ..translator_engine import local_model_name, offline_cache_status
from ..languages import language_name, narration_voice, voices_for

SAMPLES = {"km": "សូមស្វាគមន៍មកកាន់កម្មវិធីបកប្រែ Shadow", "zh": "欢迎使用 Shadow 翻译",
           "th": "ยินดีต้อนรับสู่ Shadow", "vi": "Chào mừng bạn đến với Shadow",
           "ja": "Shadow へようこそ", "ko": "Shadow에 오신 것을 환영합니다",
           "fr": "Bienvenue dans Shadow", "es": "Bienvenido a Shadow"}


class StylePreview(QWidget):
    def __init__(self, style, language="en"):
        super().__init__()
        self.style = style
        self.language = language
        self.sample = SAMPLES.get(language, "Welcome to Shadow Translator")
        self.setMinimumHeight(125)
        self.setAccessibleName("Subtitle style preview")

    def paintEvent(self, _event):
        style = self.style
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor("#202734"))
        font = QFont()
        font.setFamilies([style.font, *subtitle_fonts(self.language)[:8]])
        font.setPixelSize(max(13, round(style.size * 0.56)))
        metrics = QFontMetricsF(font)
        available = max(1, self.width() - 24)
        wrapped = QTextLayout(self.sample, font)
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        wrapped.setTextOption(option)
        wrapped.beginLayout()
        lines = []
        while (line := wrapped.createLine()).isValid():
            line.setLineWidth(available)
            lines.append(line)
        wrapped.endLayout()
        text = QPainterPath()
        line_height = metrics.lineSpacing()
        bottom = self.height() - 18 - min(70, style.margin / 3)
        y = max(metrics.ascent() + 8, bottom - (len(lines) - 1) * line_height)
        for line in lines:
            start = line.textStart()
            content = self.sample[start:start + line.textLength()].strip()
            text.addText((self.width() - metrics.horizontalAdvance(content)) / 2, y, font, content)
            y += line_height
        if style.shadow:
            painter.fillPath(text.translated(style.shadow / 2, style.shadow / 2), QColor("#101010"))
        if style.outline:
            painter.strokePath(text, QPen(QColor("#121417"), style.outline / 2,
                                         Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.fillPath(text, QColor(style.color))


def combo(items, current):
    control = ReadableSelector()
    control.addItems(items)
    control.setCurrentText(current)
    return control


def spin(value, low, high):
    control = QSpinBox()
    control.setRange(low, high)
    control.setValue(value)
    return control


class SettingsDialog(QDialog):
    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = replace(settings)
        self.setWindowTitle("Translator settings & subtitle preview")
        screen = self.screen().availableGeometry()
        self.resize(min(740, screen.width() - 36), min(700, screen.height() - 65))
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)
        layout = QVBoxLayout(content)
        translation_group = QGroupBox("Translation and Voice")
        form = responsive_form(translation_group)
        self.model = self.selector(MODELS, settings.model)
        self.engine = self.selector(ENGINES, settings.engine)
        self.llm_model = WrappingField(settings.llm_model)
        self.voice_ids = voices_for(settings.target_language)
        self.voice = self.selector(self.voice_ids, narration_voice(settings))
        self.font = combo(subtitle_fonts(settings.target_language), settings.style.font)
        if not DOCKER_PROJECT:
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
            ("Whisper model", self.model), ("Translation provider", self.engine),
            ("Qwen model (optional)" if DOCKER_PROJECT else "Ollama model name", self.llm_model), (f"{language_name(settings.target_language)} voice", self.voice),
        ):
            if not DOCKER_PROJECT or widget is not self.engine:
                form.addRow(name, widget)
        self.ollama_help = QLabel(f"Connects to {OLLAMA_ENDPOINT}. Install a local model and run Ollama in local-only mode.")
        self.ollama_help.setWordWrap(True)
        form.addRow(self.ollama_help)
        self.offline_help = QLabel()
        self.offline_help.setWordWrap(True)
        form.addRow(self.offline_help)
        layout.addWidget(translation_group)
        style_group = QGroupBox("Subtitle Style")
        style_form = responsive_form(style_group)
        for name, widget in (
            ("Font family", self.font), ("Font size", self.size), ("Text color", color_row),
            ("Outline thickness", self.outline), ("Shadow thickness", self.shadow), ("Bottom margin", self.margin),
        ):
            style_form.addRow(name, widget)
        self.engine.currentIndexChanged.connect(self.update_provider)
        self.update_provider()
        layout.addWidget(style_group)
        self.preview = StylePreview(settings.style, settings.target_language)
        style_form.addRow(self.preview)
        self.font.currentTextChanged.connect(self.refresh)
        for control in (self.size, self.outline, self.shadow, self.margin):
            control.valueChanged.connect(self.refresh)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)
        self.refresh()

    @staticmethod
    def selector(items, current):
        control = WrappingSelector()
        control.addItems(items)
        control.setCurrentText(current)
        return control

    def update_provider(self, *_):
        if DOCKER_PROJECT:
            self.llm_model.setPlaceholderText(docker_model_label())
            self.ollama_help.setText("Leave this blank to use Auto. Enter an installed Qwen model name only to override it.")
            self.llm_model.setEnabled(True)
            self.ollama_help.show()
            self.offline_help.hide()
            return
        enabled = self.engine.currentText() == OLLAMA_ENGINE
        offline = self.engine.currentText() == OFFLINE_ENGINE
        self.offline_help.setVisible(offline)
        if offline:
            self.offline_help.setText(offline_cache_status() + "\nChoose a specific source language before starting.")
        self.llm_model.setEnabled(enabled)
        self.ollama_help.setVisible(enabled)

    def current_style(self):
        return Style(self.font.currentText().strip(), self.size.value(), self.color, self.outline.value(),
                     self.shadow.value(), self.margin.value())

    def refresh(self, *_):
        self.preview.style = self.current_style()
        self.preview.setMinimumHeight(max(125, round(self.preview.style.size * 1.8)))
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
            if not DOCKER_PROJECT and self.engine.currentText() == OLLAMA_ENGINE:
                local_model_name(self.llm_model.text())
        except ValueError as error:
            QMessageBox.warning(self, "Check settings", str(error))
            return
        self.settings = replace(self.settings, model=self.model.currentText(), engine=self.engine.currentText(),
                                llm_model=self.llm_model.text().strip(),
                                voice=self.voice_ids[self.voice.currentIndex()], style=style)
        super().accept()
