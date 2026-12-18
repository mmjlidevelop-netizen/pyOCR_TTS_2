"""Flow layout, fixed-size color pill chips, and Alt-toggleable hover preview popup."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QGuiApplication, QKeyEvent, QMouseEvent, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLayoutItem,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..config import ColorFilterRule, rgb_to_hsv_int
from ..image_processing import (
    PrecomputedImageArrays,
    apply_rule_to_precomputed,
    load_color_filter_test_preview,
)
from .overlay import pil_to_qpixmap


class FlowLayout(QLayout):
    """Standard wrapping flow layout for an unlimited number of fixed-size pills."""

    def __init__(
        self,
        parent: QWidget | None = None,
        margin: int = 2,
        h_spacing: int = 6,
        v_spacing: int = 6,
    ) -> None:
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self._h_spacing = max(0, int(h_spacing))
        self._v_spacing = max(0, int(v_spacing))
        self.setContentsMargins(margin, margin, margin, margin)

    def __del__(self) -> None:
        while self.count():
            self.takeAt(0)

    def addItem(self, item: QLayoutItem) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int) -> QLayoutItem | None:
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self) -> Qt.Orientation:
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        size += QSize(
            margins.left() + margins.right(), margins.top() + margins.bottom()
        )
        return size

    def _do_layout(self, rect: QRect, *, test_only: bool) -> int:
        margins = self.contentsMargins()
        effective = rect.adjusted(
            margins.left(), margins.top(), -margins.right(), -margins.bottom()
        )
        x = effective.x()
        y = effective.y()
        line_height = 0

        for item in self._items:
            hint = item.sizeHint()
            next_x = x + hint.width() + self._h_spacing
            if next_x - self._h_spacing > effective.right() and line_height > 0:
                x = effective.x()
                y = y + line_height + self._v_spacing
                next_x = x + hint.width() + self._h_spacing
                line_height = 0

            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), hint))

            x = next_x
            line_height = max(line_height, hint.height())

        return y + line_height - rect.y() + margins.bottom()


class ColorPillWidget(QFrame):
    """Fixed-size color pill showing a circular swatch, #RRGGBB hex, and RGB/HSV badge."""

    PILL_WIDTH = 132
    PILL_HEIGHT = 28

    edit_requested = Signal(str)
    toggle_enabled_requested = Signal(str)
    context_menu_requested = Signal(str, QPoint)
    hover_entered = Signal(str, object)
    hover_left = Signal(str)

    def __init__(
        self,
        rule: ColorFilterRule,
        *,
        is_editing: bool = False,
        is_replacing: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._rule_id = rule.id
        self._hovered = False
        self._is_editing = is_editing
        self._is_replacing = is_replacing

        self.setFixedSize(self.PILL_WIDTH, self.PILL_HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._on_context_menu)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(7, 3, 8, 3)
        layout.setSpacing(6)

        self._swatch = QLabel()
        self._swatch.setFixedSize(14, 14)
        self._swatch.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        layout.addWidget(self._swatch)

        self._hex_lbl = QLabel()
        self._hex_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        layout.addWidget(self._hex_lbl, stretch=1)

        self._mode_lbl = QLabel()
        self._mode_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        layout.addWidget(self._mode_lbl)

        self.update_from_rule(rule, is_editing=is_editing, is_replacing=is_replacing)

    @property
    def rule_id(self) -> str:
        return self._rule_id

    def update_from_rule(
        self,
        rule: ColorFilterRule,
        *,
        is_editing: bool | None = None,
        is_replacing: bool | None = None,
    ) -> None:
        self._rule_id = rule.id
        if is_editing is not None:
            self._is_editing = is_editing
        if is_replacing is not None:
            self._is_replacing = is_replacing
        self._rule_snapshot = rule

        r, g, b = rule.rgb
        hex_text = rule.hex_code
        mode_text = rule.mode.upper()

        self._hex_lbl.setText(hex_text)
        self._mode_lbl.setText(mode_text)

        swatch_border = "#86efac" if rule.enabled else "#facc15"
        self._swatch.setStyleSheet(
            f"background-color: rgb({r}, {g}, {b}); "
            f"border: 1px solid {swatch_border}; "
            "border-radius: 7px;"
        )

        if rule.enabled:
            self._hex_lbl.setStyleSheet(
                "border: none; background: transparent; color: #dcfce7; "
                'font-family: "Consolas", "Cascadia Mono", monospace; '
                "font-size: 11px; font-weight: 600;"
            )
            mode_color = "#7dd3fc" if rule.mode == "hsv" else "#86efac"
            self._mode_lbl.setStyleSheet(
                f"border: none; background: transparent; color: {mode_color}; "
                "font-size: 9px; font-weight: 700;"
            )
        else:
            self._hex_lbl.setStyleSheet(
                "border: none; background: transparent; color: #fde047; "
                'font-family: "Consolas", "Cascadia Mono", monospace; '
                "font-size: 11px; text-decoration: line-through;"
            )
            self._mode_lbl.setStyleSheet(
                "border: none; background: transparent; color: #eab308; "
                "font-size: 9px; font-weight: 600;"
            )

        self._apply_frame_style()

    def _apply_frame_style(self) -> None:
        enabled = getattr(self, "_rule_snapshot", None)
        is_enabled = enabled.enabled if enabled is not None else True

        if self._is_replacing:
            bg = "#3b1d0d"
            border = "2px solid #f97316"
        elif self._is_editing:
            bg = "#163829" if is_enabled else "#3b2f10"
            border = "2px solid #38bdf8"
        elif self._hovered:
            if is_enabled:
                bg = "#163829"
                border = "1px solid #4ade80"
            else:
                bg = "#3b2f10"
                border = "1px dashed #facc15"
        elif is_enabled:
            bg = "#122b20"
            border = "1px solid #22c55e"
        else:
            bg = "#2b220c"
            border = "1px dashed #eab308"

        self.setStyleSheet(
            f"ColorPillWidget {{ background-color: {bg}; border: {border}; "
            "border-radius: 14px; }}"
        )

    def _on_context_menu(self, pos: QPoint) -> None:
        self.context_menu_requested.emit(self._rule_id, self.mapToGlobal(pos))

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.edit_requested.emit(self._rule_id)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.MiddleButton:
            self.toggle_enabled_requested.emit(self._rule_id)
            event.accept()
            return
        super().mousePressEvent(event)

    def enterEvent(self, event: QEvent) -> None:
        self._hovered = True
        self._apply_frame_style()
        self.hover_entered.emit(self._rule_id, self)
        super().enterEvent(event)

    def leaveEvent(self, event: QEvent) -> None:
        self._hovered = False
        self._apply_frame_style()
        self.hover_left.emit(self._rule_id)
        super().leaveEvent(event)


class ColorFilterHoverPopup(QFrame):
    """Frameless hover popup showing color_filter_test.webp After/Before (Alt toggles)."""

    PREVIEW_W = 544
    PREVIEW_H = 306

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(
            parent,
            Qt.WindowType.ToolTip
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setStyleSheet(
            "ColorFilterHoverPopup { background-color: #0b1220; "
            "border: 1px solid #38bdf8; border-radius: 8px; }"
        )

        self._precomputed: PrecomputedImageArrays | None = None
        self._before_pixmap: QPixmap | None = None
        self._after_pixmap: QPixmap | None = None
        self._show_before = False
        self._current_rule_id: str | None = None
        self._filter_installed = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 8)
        layout.setSpacing(6)

        header = QHBoxLayout()
        header.setSpacing(6)

        self._swatch = QLabel()
        self._swatch.setFixedSize(14, 14)
        header.addWidget(self._swatch)

        self._lbl_title = QLabel()
        self._lbl_title.setStyleSheet(
            "border: none; background: transparent; color: #f8fafc; "
            "font-size: 12px; font-weight: 600;"
        )
        header.addWidget(self._lbl_title, stretch=1)

        self._lbl_mode_badge = QLabel()
        header.addWidget(self._lbl_mode_badge)
        layout.addLayout(header)

        self._lbl_image = QLabel()
        self._lbl_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_image.setFixedSize(self.PREVIEW_W, self.PREVIEW_H)
        self._lbl_image.setStyleSheet(
            "border: 1px solid #334155; border-radius: 4px; background-color: #0b1220;"
        )
        layout.addWidget(self._lbl_image, alignment=Qt.AlignmentFlag.AlignCenter)
        self.setFixedWidth(self.PREVIEW_W + 18)

        self._lbl_footer = QLabel(
            "雙擊編輯｜中鍵啟用/停用｜右鍵選單｜按一下 Alt 切換 Before / After"
        )
        self._lbl_footer.setStyleSheet(
            "border: none; background: transparent; color: #94a3b8; font-size: 11px;"
        )
        layout.addWidget(self._lbl_footer)

    @property
    def is_showing_before(self) -> bool:
        return self._show_before

    @property
    def current_rule_id(self) -> str | None:
        return self._current_rule_id

    def _ensure_test_image(self) -> PrecomputedImageArrays | None:
        if self._precomputed is None:
            self._precomputed = load_color_filter_test_preview(
                self.PREVIEW_W, self.PREVIEW_H
            )
            if self._precomputed is not None:
                self._before_pixmap = pil_to_qpixmap(self._precomputed.pil_image)
        return self._precomputed

    def show_for_rule(self, rule: ColorFilterRule, anchor_widget: QWidget) -> None:
        pre = self._ensure_test_image()
        if pre is None:
            return

        self._current_rule_id = rule.id
        self._show_before = False

        filtered_img = apply_rule_to_precomputed(pre, rule)
        self._after_pixmap = pil_to_qpixmap(filtered_img)

        r, g, b = rule.rgb
        h, s, v = rgb_to_hsv_int(r, g, b)
        self._swatch.setStyleSheet(
            f"background-color: rgb({r}, {g}, {b}); "
            "border: 1px solid #94a3b8; border-radius: 7px;"
        )
        status_text = "啟用" if rule.enabled else "停用"
        self._lbl_title.setText(
            f"{rule.hex_code} · {rule.mode.upper()} · {status_text}"
        )

        self._update_displayed_view()
        self.adjustSize()
        self._position_near(anchor_widget)
        self.show()
        self._install_alt_filter()

    def refresh_rule(self, rule: ColorFilterRule) -> None:
        """Re-render the After preview if currently showing this rule."""
        if not self.isVisible() or self._current_rule_id != rule.id:
            return
        pre = self._ensure_test_image()
        if pre is None:
            return
        self._after_pixmap = pil_to_qpixmap(apply_rule_to_precomputed(pre, rule))
        r, g, b = rule.rgb
        h, s, v = rgb_to_hsv_int(r, g, b)
        self._swatch.setStyleSheet(
            f"background-color: rgb({r}, {g}, {b}); "
            "border: 1px solid #94a3b8; border-radius: 7px;"
        )
        status_text = "啟用" if rule.enabled else "停用"
        self._lbl_title.setText(
            f"{rule.hex_code} · {rule.mode.upper()} · {status_text}"
        )
        self._update_displayed_view()

    def toggle_before_after(self) -> bool:
        """Toggle between Before (original test chart) and After (filtered). Returns is_before."""
        self._show_before = not self._show_before
        self._update_displayed_view()
        return self._show_before

    def _update_displayed_view(self) -> None:
        pixmap = self._before_pixmap if self._show_before else self._after_pixmap
        if pixmap is not None:
            scaled = pixmap.scaled(
                self._lbl_image.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self._lbl_image.setPixmap(scaled)

        if self._show_before:
            self._lbl_mode_badge.setText("BEFORE 原圖（按 Alt 切濾鏡）")
            self._lbl_mode_badge.setStyleSheet(
                "background-color: #7c2d12; border: 1px solid #fb923c; "
                "border-radius: 4px; padding: 2px 7px; color: #ffedd5; "
                "font-size: 11px; font-weight: 600;"
            )
        else:
            self._lbl_mode_badge.setText("AFTER 濾鏡結果（按 Alt 切原圖）")
            self._lbl_mode_badge.setStyleSheet(
                "background-color: #075985; border: 1px solid #38bdf8; "
                "border-radius: 4px; padding: 2px 7px; color: #e0f2fe; "
                "font-size: 11px; font-weight: 600;"
            )

    def _position_near(self, anchor_widget: QWidget) -> None:
        top_left = anchor_widget.mapToGlobal(QPoint(0, 0))
        bottom_left = anchor_widget.mapToGlobal(QPoint(0, anchor_widget.height()))
        screen = (
            QGuiApplication.screenAt(top_left) or QGuiApplication.primaryScreen()
        )
        popup_w = self.width()
        popup_h = self.height()

        x = bottom_left.x()
        y = bottom_left.y() + 8
        if screen is not None:
            avail = screen.availableGeometry()
            if y + popup_h > avail.bottom() - 8:
                y = top_left.y() - popup_h - 8
            x = max(avail.left() + 8, min(avail.right() - popup_w - 8, x))
            y = max(avail.top() + 8, min(avail.bottom() - popup_h - 8, y))
        self.move(x, y)

    def _install_alt_filter(self) -> None:
        app = QApplication.instance()
        if app is not None and not self._filter_installed:
            app.installEventFilter(self)
            self._filter_installed = True

    def _remove_alt_filter(self) -> None:
        app = QApplication.instance()
        if app is not None and self._filter_installed:
            app.removeEventFilter(self)
            self._filter_installed = False

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if self.isVisible() and event.type() == QEvent.Type.KeyPress:
            key_event = event
            if (
                isinstance(key_event, QKeyEvent)
                and key_event.key() == Qt.Key.Key_Alt
                and not key_event.isAutoRepeat()
            ):
                self.toggle_before_after()
                key_event.accept()
                return True
        return super().eventFilter(watched, event)

    def hideEvent(self, event) -> None:  # type: ignore[override]
        self._remove_alt_filter()
        self._current_rule_id = None
        super().hideEvent(event)
