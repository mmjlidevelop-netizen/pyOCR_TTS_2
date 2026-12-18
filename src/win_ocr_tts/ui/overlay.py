"""Fullscreen translucent rectangle selector overlay for screen capture."""

from __future__ import annotations

from PIL import Image
from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QWidget

from ..capture import get_physical_cursor_pos
from ..config import CaptureRegion


def pil_to_qpixmap(image: Image.Image) -> QPixmap:
    """Convert a PIL Image into a self-owned QPixmap."""
    rgb = image if image.mode == "RGB" else image.convert("RGB")
    data = rgb.tobytes("raw", "RGB")
    qimg = QImage(
        data,
        rgb.width,
        rgb.height,
        rgb.width * 3,
        QImage.Format.Format_RGB888,
    ).copy()
    return QPixmap.fromImage(qimg)


class RegionSelectorOverlay(QWidget):
    """Cross-monitor fullscreen overlay that lets the user drag a rectangle.

    Emits ``region_selected(CaptureRegion, PIL.Image)`` where the PIL image is
    cropped directly from the frozen virtual-screen capture so transient text
    (such as subtitles) never disappears while dragging.
    """

    region_selected = Signal(object, object)
    canceled = Signal()

    def __init__(
        self,
        frozen_image: Image.Image,
        virtual_region: CaptureRegion,
        banner_text: str = "拖曳滑鼠框選截圖區域（按 Esc 或右鍵取消）",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._frozen_image = frozen_image
        self._virtual_region = virtual_region
        self._bg_pixmap = pil_to_qpixmap(frozen_image)
        self._banner_text = banner_text

        self._dragging = False
        self._start_local = QPoint()
        self._end_local = QPoint()
        self._start_phys: tuple[int, int] | None = None
        self._end_phys: tuple[int, int] | None = None

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setMouseTracking(True)

        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            self.setGeometry(screen.virtualGeometry())

    def _current_local_rect(self) -> QRect:
        return QRect(self._start_local, self._end_local).normalized()

    def _compute_physical_region(self) -> CaptureRegion | None:
        if self._start_phys is not None and self._end_phys is not None:
            x1, y1 = self._start_phys
            x2, y2 = self._end_phys
            left = min(x1, x2)
            top = min(y1, y2)
            width = abs(x2 - x1)
            height = abs(y2 - y1)
            region = CaptureRegion(left=left, top=top, width=width, height=height)
            return region if width >= 4 and height >= 4 else None

        local_rect = self._current_local_rect()
        if local_rect.width() < 4 or local_rect.height() < 4:
            return None
        w_scale = self._virtual_region.width / max(1, self.width())
        h_scale = self._virtual_region.height / max(1, self.height())
        left = self._virtual_region.left + int(round(local_rect.left() * w_scale))
        top = self._virtual_region.top + int(round(local_rect.top() * h_scale))
        width = max(1, int(round(local_rect.width() * w_scale)))
        height = max(1, int(round(local_rect.height() * h_scale)))
        return CaptureRegion(left=left, top=top, width=width, height=height)

    def _crop_from_frozen(self, region: CaptureRegion) -> Image.Image:
        rel_left = max(0, region.left - self._virtual_region.left)
        rel_top = max(0, region.top - self._virtual_region.top)
        rel_right = min(self._frozen_image.width, rel_left + region.width)
        rel_bottom = min(self._frozen_image.height, rel_top + region.height)
        if rel_right <= rel_left or rel_bottom <= rel_top:
            raise ValueError("選取區域超出螢幕範圍。")
        return self._frozen_image.crop((rel_left, rel_top, rel_right, rel_bottom))

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Draw frozen desktop screenshot
        painter.drawPixmap(self.rect(), self._bg_pixmap)

        # Darken full overlay
        dim_color = QColor(0, 0, 0, 120)
        if self._dragging:
            sel = self._current_local_rect()
            # Dim outside selection while keeping selected region bright
            painter.fillRect(0, 0, self.width(), sel.top(), dim_color)
            painter.fillRect(
                0, sel.bottom() + 1, self.width(), self.height() - sel.bottom() - 1, dim_color
            )
            painter.fillRect(0, sel.top(), sel.left(), sel.height(), dim_color)
            painter.fillRect(
                sel.right() + 1, sel.top(), self.width() - sel.right() - 1, sel.height(), dim_color
            )

            # Selection border
            pen = QPen(QColor("#38bdf8"), 2)
            painter.setPen(pen)
            painter.drawRect(sel)

            # Size badge near selection
            badge_text = f"{sel.width()} × {sel.height()}"
            font = QFont("Segoe UI", 10, QFont.Weight.DemiBold)
            painter.setFont(font)
            fm = painter.fontMetrics()
            tw = fm.horizontalAdvance(badge_text) + 16
            th = fm.height() + 8
            bx = max(8, min(self.width() - tw - 8, sel.left()))
            by = sel.top() - th - 6 if sel.top() - th - 6 > 44 else sel.bottom() + 6
            badge_rect = QRect(bx, by, tw, th)
            painter.setBrush(QColor(15, 23, 42, 220))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(badge_rect, 4, 4)
            painter.setPen(QColor("#f8fafc"))
            painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, badge_text)
        else:
            painter.fillRect(self.rect(), dim_color)

        # Top instruction banner (centered on primary screen)
        banner_font = QFont("Segoe UI", 11, QFont.Weight.DemiBold)
        painter.setFont(banner_font)
        fm = painter.fontMetrics()
        bw = fm.horizontalAdvance(self._banner_text) + 32
        bh = fm.height() + 14
        primary = QGuiApplication.primaryScreen()
        if primary is not None:
            pgeo = primary.geometry()
            local_center_x = (pgeo.x() - self.x()) + pgeo.width() // 2
            local_top_y = (pgeo.y() - self.y()) + 18
        else:
            local_center_x = self.width() // 2
            local_top_y = 18
        banner_rect = QRect(local_center_x - bw // 2, local_top_y, bw, bh)
        painter.setBrush(QColor(15, 23, 42, 230))
        painter.setPen(QPen(QColor("#38bdf8"), 1))
        painter.drawRoundedRect(banner_rect, 8, 8)
        painter.setPen(QColor("#f8fafc"))
        painter.drawText(banner_rect, Qt.AlignmentFlag.AlignCenter, self._banner_text)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.RightButton:
            self._cancel()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._start_local = event.position().toPoint()
            self._end_local = self._start_local
            self._start_phys = get_physical_cursor_pos()
            self._end_phys = self._start_phys
            self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging:
            self._end_local = event.position().toPoint()
            self._end_phys = get_physical_cursor_pos()
            self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            self._end_local = event.position().toPoint()
            self._end_phys = get_physical_cursor_pos()
            region = self._compute_physical_region()
            self.hide()
            if region is None:
                self.canceled.emit()
            else:
                try:
                    cropped = self._crop_from_frozen(region)
                except ValueError:
                    self.canceled.emit()
                else:
                    self.region_selected.emit(region, cropped)
            self.close()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self._cancel()
            return
        super().keyPressEvent(event)

    def _cancel(self) -> None:
        self._dragging = False
        self.hide()
        self.canceled.emit()
        self.close()
