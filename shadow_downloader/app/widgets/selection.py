"""Shared checkbox icons and table selection controls."""
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QHeaderView, QStyle, QStyledItemDelegate, QStyleOptionViewItem


def draw_check(painter, rect, state, *, enabled=True, hover=False):
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    x, y = rect.center().x(), rect.center().y()
    checked = state != Qt.CheckState.Unchecked
    border = "#b29aff" if checked or hover else "#788497"
    fill = "#754fe7" if checked else "#292638" if hover else "#1d212b"
    if not enabled:
        border, fill = "#555e6f", "#252a34"
    painter.setPen(QPen(QColor(border), 1.25))
    painter.setBrush(QColor(fill))
    painter.drawRoundedRect(QRectF(x - 7.5, y - 7.5, 15, 15), 3.5, 3.5)
    painter.setPen(QPen(QColor("#f8f5ff" if enabled else "#a1a9b8"), 1.8,
                        Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    if state == Qt.CheckState.Checked:
        painter.drawPolyline(QPolygonF([QPointF(x - 3.8, y), QPointF(x - 1.1, y + 2.7), QPointF(x + 4.4, y - 3.1)]))
    elif state == Qt.CheckState.PartiallyChecked:
        painter.drawLine(QPointF(x - 3.5, y), QPointF(x + 3.5, y))
    painter.restore()


def selection_icon(state):
    icon = QIcon()
    for enabled, mode in ((True, QIcon.Mode.Normal), (False, QIcon.Mode.Disabled)):
        pixmap = QPixmap(36, 36)
        pixmap.setDevicePixelRatio(2)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        draw_check(painter, QRectF(0, 0, 18, 18), state, enabled=enabled)
        painter.end()
        icon.addPixmap(pixmap, mode)
    return icon


class SelectionHeader(QHeaderView):
    toggle_requested = Signal()

    def __init__(self, parent):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.check_state = Qt.CheckState.Unchecked
        self.check_enabled = False
        self.check_pressed = False

    def update_selection(self, state, enabled):
        if (self.check_state, self.check_enabled) != (state, enabled):
            self.check_state, self.check_enabled = state, enabled
            self.updateSection(0)

    def paintSection(self, painter, rect, index):
        painter.save()
        super().paintSection(painter, rect, index)
        painter.restore()
        if index == 0:
            draw_check(painter, QRectF(rect), self.check_state, enabled=self.check_enabled)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.logicalIndexAt(event.position().toPoint()) == 0:
            self.check_pressed = True
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if self.check_pressed and event.button() == Qt.MouseButton.LeftButton:
            self.check_pressed = False
            if self.check_enabled and self.logicalIndexAt(event.position().toPoint()) == 0:
                self.toggle_requested.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)


class VideoCheckDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        cell = QStyleOptionViewItem(option)
        self.initStyleOption(cell, index)
        state = cell.checkState
        cell.features &= ~QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator
        style = cell.widget.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, cell, painter, cell.widget)
        draw_check(painter, QRectF(cell.rect), state,
                   enabled=bool(cell.state & QStyle.StateFlag.State_Enabled),
                   hover=bool(cell.state & QStyle.StateFlag.State_MouseOver))

    def editorEvent(self, event, model, option, index):
        if index.flags() & Qt.ItemFlag.ItemIsUserCheckable and event.type() in (
            QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease, QEvent.Type.MouseButtonDblClick,
        ):
            if event.button() != Qt.MouseButton.LeftButton or not option.rect.contains(event.position().toPoint()):
                return False
            if event.type() == QEvent.Type.MouseButtonRelease:
                state = index.data(Qt.ItemDataRole.CheckStateRole)
                new_state = Qt.CheckState.Unchecked if state == Qt.CheckState.Checked.value else Qt.CheckState.Checked
                return model.setData(index, new_state.value, Qt.ItemDataRole.CheckStateRole)
            return True
        return super().editorEvent(event, model, option, index)
