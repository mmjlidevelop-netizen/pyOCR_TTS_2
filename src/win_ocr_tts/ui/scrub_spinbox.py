"""Compact numeric spinbox with wheel acceleration and drag-to-scrub labels."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtWidgets import QAbstractSpinBox, QLabel, QSpinBox, QWidget


class ScrubSpinBox(QSpinBox):
    """Compact QSpinBox supporting hover mouse-wheel (±1 / Shift ±10) and exact typing."""

    def __init__(
        self,
        minimum: int = 0,
        maximum: int = 255,
        value: int = 0,
        *,
        suffix: str = "",
        fast_step: int = 10,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._fast_step = max(1, int(fast_step))
        self.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.setRange(int(minimum), int(maximum))
        self.setValue(int(value))
        if suffix:
            self.setSuffix(suffix)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setKeyboardTracking(True)
        self.setAccelerated(True)
        self._update_compact_width()
        self.setToolTip(
            "可直接輸入數值、按上下鍵，或滑鼠滾輪微調（按住 Shift 每次 ±"
            f"{self._fast_step}）"
        )

    def _update_compact_width(self) -> None:
        max_digits = max(len(str(self.minimum())), len(str(self.maximum())))
        sample = ("8" * max_digits) + self.suffix()
        text_w = self.fontMetrics().horizontalAdvance(sample)
        self.setFixedWidth(max(56, text_w + 26))

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() in (
            QEvent.Type.FontChange,
            QEvent.Type.StyleChange,
            QEvent.Type.Polish,
        ):
            self._update_compact_width()

    def wheelEvent(self, event: QWheelEvent) -> None:
        if not self.isEnabled():
            event.ignore()
            return
        delta_y = event.angleDelta().y()
        if delta_y == 0:
            event.ignore()
            return
        direction = 1 if delta_y > 0 else -1
        step = (
            self._fast_step
            if (event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            else self.singleStep()
        )
        new_val = max(self.minimum(), min(self.maximum(), self.value() + direction * step))
        if new_val != self.value():
            self.setValue(new_val)
        event.accept()


class ScrubLabel(QLabel):
    """Draggable parameter label (Blender/Photoshop-style drag-to-scrub)."""

    scrub_started = Signal()
    scrub_finished = Signal()

    def __init__(
        self,
        text: str,
        target: ScrubSpinBox,
        *,
        pixels_per_step: int = 3,
        fast_multiplier: int = 5,
        on_double_click: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(text, parent)
        self._target = target
        self._pixels_per_step = max(1, int(pixels_per_step))
        self._fast_multiplier = max(1, int(fast_multiplier))
        self._on_double_click = on_double_click
        self._dragging = False
        self._drag_moved = False
        self._drag_start_x = 0.0
        self._drag_start_val = 0

        self.setCursor(Qt.CursorShape.SizeHorCursor)
        self.setStyleSheet(
            "color: #cbd5e1; border: none; background: transparent; padding: 0 2px;"
        )
        hint = "按住左鍵左右拖曳可連續微調（按住 Shift 加速）"
        if on_double_click is not None:
            hint += "｜雙擊還原預設值"
        self.setToolTip(hint)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._target.isEnabled():
            self._dragging = True
            self._drag_moved = False
            self._drag_start_x = event.globalPosition().x()
            self._drag_start_val = self._target.value()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging and self._target.isEnabled():
            dx = event.globalPosition().x() - self._drag_start_x
            steps = int(dx // self._pixels_per_step)
            mult = (
                self._fast_multiplier
                if (event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
                else 1
            )
            new_val = max(
                self._target.minimum(),
                min(self._target.maximum(), self._drag_start_val + steps * mult),
            )
            if new_val != self._target.value():
                if not self._drag_moved:
                    self._drag_moved = True
                    self.scrub_started.emit()
                self._target.setValue(new_val)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            was_moved = self._drag_moved
            self._drag_moved = False
            if was_moved:
                self.scrub_finished.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self._target.isEnabled()
            and self._on_double_click is not None
        ):
            self._dragging = False
            self._drag_moved = False
            self._on_double_click()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)
