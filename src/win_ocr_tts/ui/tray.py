"""System tray icon and context menu controller."""

from __future__ import annotations

from PySide6.QtCore import QObject, QRect, Qt, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon


def create_app_icon(paused: bool = False) -> QIcon:
    """Render a crisp vector-painted application icon with no external assets."""
    bg_hex = "#64748b" if paused else "#2563eb"
    icon = QIcon()
    for size in (16, 24, 32, 48, 64):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        margin = max(1, size // 16)
        rect = QRect(margin, margin, size - margin * 2, size - margin * 2)
        painter.setBrush(QColor(bg_hex))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(rect, size * 0.22, size * 0.22)

        painter.setPen(QColor("#ffffff"))
        font = QFont("Segoe UI", max(7, int(size * 0.44)), QFont.Weight.Bold)
        painter.setFont(font)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "文")

        if paused:
            # Small amber indicator dot at bottom-right when hotkeys are paused
            dot = max(4, size // 3)
            dot_rect = QRect(size - dot - margin, size - dot - margin, dot, dot)
            painter.setBrush(QColor("#f59e0b"))
            painter.drawEllipse(dot_rect)

        painter.end()
        icon.addPixmap(pixmap)
    return icon


class TrayController(QObject):
    """Manages QSystemTrayIcon, quick-action menu, and tray notifications."""

    show_window_requested = Signal()
    capture_region_requested = Signal()
    set_default_region_requested = Signal()
    capture_default_region_requested = Signal()
    stop_speaking_requested = Signal()
    pause_hotkeys_requested = Signal()
    resume_hotkeys_requested = Signal()
    quit_requested = Signal()

    def __init__(self, icon: QIcon, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._icon_active = icon
        self._icon_paused = create_app_icon(paused=True)
        self._tray = QSystemTrayIcon(icon, self)
        self._tray.setToolTip("Win11 離線截圖 OCR + TTS")

        menu = QMenu()
        self._act_show = QAction("顯示主視窗", menu)
        self._act_show.triggered.connect(self.show_window_requested.emit)
        menu.addAction(self._act_show)

        menu.addSeparator()

        self._act_capture = QAction("框選截圖並朗讀", menu)
        self._act_capture.triggered.connect(self.capture_region_requested.emit)
        menu.addAction(self._act_capture)

        self._act_set_default = QAction("設定預設截圖區域", menu)
        self._act_set_default.triggered.connect(self.set_default_region_requested.emit)
        menu.addAction(self._act_set_default)

        self._act_cap_default = QAction("擷取預設區域並朗讀", menu)
        self._act_cap_default.triggered.connect(
            self.capture_default_region_requested.emit
        )
        menu.addAction(self._act_cap_default)

        self._act_stop = QAction("停止朗讀", menu)
        self._act_stop.triggered.connect(self.stop_speaking_requested.emit)
        menu.addAction(self._act_stop)

        menu.addSeparator()

        self._act_pause_hotkeys = QAction("暫停快捷鍵 (Pause)", menu)
        self._act_pause_hotkeys.triggered.connect(self.pause_hotkeys_requested.emit)
        menu.addAction(self._act_pause_hotkeys)

        self._act_resume_hotkeys = QAction("恢復快捷鍵 (Resume)", menu)
        self._act_resume_hotkeys.triggered.connect(self.resume_hotkeys_requested.emit)
        self._act_resume_hotkeys.setEnabled(False)
        menu.addAction(self._act_resume_hotkeys)

        menu.addSeparator()

        self._act_quit = QAction("結束程式", menu)
        self._act_quit.triggered.connect(self.quit_requested.emit)
        menu.addAction(self._act_quit)

        self._menu = menu
        self._tray.setContextMenu(menu)
        self._tray.activated.connect(self._on_activated)

    def show(self) -> None:
        if QSystemTrayIcon.isSystemTrayAvailable():
            self._tray.show()

    def hide(self) -> None:
        self._tray.hide()

    def set_hotkeys_paused(self, paused: bool) -> None:
        """Update Pause/Resume menu items, icon badge, and tooltip."""
        self._act_pause_hotkeys.setEnabled(not paused)
        self._act_resume_hotkeys.setEnabled(paused)
        self._tray.setIcon(self._icon_paused if paused else self._icon_active)
        if paused:
            self._tray.setToolTip("Win11 離線截圖 OCR + TTS（快捷鍵已暫停）")
        else:
            self._tray.setToolTip("Win11 離線截圖 OCR + TTS")

    def notify(self, title: str, message: str, duration_ms: int = 2500) -> None:
        if QSystemTrayIcon.isSystemTrayAvailable() and self._tray.isVisible():
            self._tray.showMessage(
                title,
                message,
                QSystemTrayIcon.MessageIcon.Information,
                duration_ms,
            )

    def update_hotkey_labels(
        self,
        capture_region: str,
        set_default_region: str,
        capture_default_region: str,
        stop_speaking: str,
    ) -> None:
        self._act_capture.setText(
            f"框選截圖並朗讀 ({capture_region})" if capture_region else "框選截圖並朗讀"
        )
        self._act_set_default.setText(
            f"設定預設截圖區域 ({set_default_region})"
            if set_default_region
            else "設定預設截圖區域"
        )
        self._act_cap_default.setText(
            f"擷取預設區域並朗讀 ({capture_default_region})"
            if capture_default_region
            else "擷取預設區域並朗讀"
        )
        self._act_stop.setText(
            f"停止朗讀 ({stop_speaking})" if stop_speaking else "停止朗讀"
        )

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.DoubleClick,
            QSystemTrayIcon.ActivationReason.Trigger,
        ):
            self.show_window_requested.emit()
