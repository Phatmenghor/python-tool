"""Responsive fields and dropdowns for compact settings windows."""
import math

from PySide6.QtCore import Qt
from PySide6.QtGui import QPalette, QTextOption
from PySide6.QtWidgets import QFormLayout, QSizePolicy, QStyle, QStyleOptionComboBox, QStylePainter, QTextEdit

from .selector import ReadableSelector

WRAP = Qt.TextFlag.TextWordWrap | Qt.TextFlag.TextWrapAnywhere


def responsive_form(container):
    form = QFormLayout(container)
    form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    return form


class WrappingField(QTextEdit):
    """Display a single logical value over as many visual lines as needed."""

    def __init__(self, value="", *, read_only=False):
        super().__init__()
        self.setAcceptRichText(False)
        self.setReadOnly(read_only)
        self.setTabChangesFocus(True)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setText(value)
        self.document().documentLayout().documentSizeChanged.connect(self.fit_height)
        self.fit_height()

    def text(self):
        return "".join(self.toPlainText().splitlines())

    def setText(self, value):
        self.setPlainText(value)

    def fit_height(self, *_):
        height = math.ceil(self.document().size().height()) + 2 * self.frameWidth()
        wanted = min(135, max(34, height))
        if wanted != self.minimumHeight():
            self.setFixedHeight(wanted)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_height()

    def keyPressEvent(self, event):
        if not self.isReadOnly() and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.focusNextChild()
            event.accept()
            return
        super().keyPressEvent(event)


class WrappingSelector(ReadableSelector):
    def __init__(self):
        super().__init__()
        self.setMinimumContentsLength(6)
        self.currentTextChanged.connect(self.fit_height)
        self.fit_height()

    def fit_height(self, *_):
        width = max(40, self.width() - 36)
        bounds = self.fontMetrics().boundingRect(0, 0, width, 2000, int(WRAP), self.currentText())
        height = max(34, bounds.height() + 16)
        if height != self.minimumHeight():
            self.setMinimumHeight(height)
            self.updateGeometry()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_height()

    def paintEvent(self, event):
        if self.isEditable():
            super().paintEvent(event)
            return
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        painter = QStylePainter(self)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
        field = self.style().subControlRect(
            QStyle.ComplexControl.CC_ComboBox, option, QStyle.SubControl.SC_ComboBoxEditField, self
        )
        group = QPalette.ColorGroup.Normal if self.isEnabled() else QPalette.ColorGroup.Disabled
        painter.setPen(self.palette().color(group, QPalette.ColorRole.ButtonText))
        painter.drawText(field.adjusted(2, 0, -2, 0), int(WRAP) | int(Qt.AlignmentFlag.AlignVCenter), self.currentText())
        painter.end()
        self.paint_arrow()
