"""Dropdowns with consistent highlighting and readable option labels."""
from PySide6.QtCore import QEvent, QModelIndex, QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QComboBox, QSizePolicy, QStyle, QStyleOptionComboBox


class ReadableSelector(QComboBox):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizeAdjustPolicy(self.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(12)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.setMaxVisibleItems(12)
        self.currentTextChanged.connect(self.setToolTip)
        self.view().setTextElideMode(Qt.TextElideMode.ElideNone)
        self.pressed_item = QModelIndex()

    def paintEvent(self, event):
        super().paintEvent(event)
        self.paint_arrow()

    def paint_arrow(self):
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        arrow = self.style().subControlRect(
            QStyle.ComplexControl.CC_ComboBox, option, QStyle.SubControl.SC_ComboBoxArrow, self
        )
        center = arrow.center()
        points = QPolygonF([
            QPointF(center.x() - 4, center.y() - 2),
            QPointF(center.x(), center.y() + 2),
            QPointF(center.x() + 4, center.y() - 2),
        ])
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = "#c5b4ff" if self.isEnabled() else "#717989"
        painter.setPen(QPen(QColor(color), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawPolyline(points)

    def showPopup(self):
        view = self.view()
        metrics = view.fontMetrics()
        width = max((metrics.horizontalAdvance(self.itemText(index)) for index in range(self.count())), default=0)
        screen = self.screen().availableGeometry().width()
        target = min(screen, max(self.width(), width + 54))
        self.pressed_item = QModelIndex()
        super().showPopup()
        view.viewport().installEventFilter(self)
        popup = view.window()
        if popup is not self.window():
            geometry = self.screen().availableGeometry()
            popup.resize(target, popup.height())
            popup.move(max(geometry.left(), min(popup.x(), geometry.right() - target + 1)), popup.y())

    def eventFilter(self, obj, event):
        view = self.view()
        if obj is view.viewport() and event.type() in (
            QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease,
        ) and event.button() == Qt.MouseButton.LeftButton:
            index = view.indexAt(event.position().toPoint())
            if event.type() == QEvent.Type.MouseButtonPress:
                self.pressed_item = index
            else:
                pressed = self.pressed_item
                self.pressed_item = QModelIndex()
                if index.isValid() and index == pressed and index.flags() & Qt.ItemFlag.ItemIsEnabled:
                    self.setCurrentIndex(index.row())
                    self.hidePopup()
                    self.textActivated.emit(self.currentText())
                    self.activated.emit(index.row())
                    return True
        return super().eventFilter(obj, event)


class ActionSelector(ReadableSelector):
    """Run an explicit command, then return to the dropdown label."""

    def __init__(self, label, parent=None):
        super().__init__(parent)
        self.commands = {}
        self.setPlaceholderText(label)
        self.setAccessibleName(label)
        self.setMinimumContentsLength(len(label))
        self.activated.connect(self.run_command)

    def add_command(self, name, callback):
        self.commands[name] = callback
        self.addItem(name)
        self.setCurrentIndex(-1)

    def set_command_enabled(self, name, enabled):
        self.model().item(self.findText(name)).setEnabled(enabled)

    def run_command(self, index):
        name = self.itemText(index)
        self.setCurrentIndex(-1)
        self.commands[name]()

    def keyPressEvent(self, event):
        if self.view().isVisible():
            super().keyPressEvent(event)
        elif event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter,
                             Qt.Key.Key_Down, Qt.Key.Key_Up, Qt.Key.Key_F4):
            self.showPopup()
            event.accept()
        else:
            event.ignore()

    def wheelEvent(self, event):
        event.ignore()
