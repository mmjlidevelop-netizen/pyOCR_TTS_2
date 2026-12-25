"""Main PySide6 window for Windows 11 offline Screenshot + OCR + TTS."""

from __future__ import annotations

from importlib import resources
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QEvent, QObject, QPoint, QRect, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QCloseEvent,
    QColor,
    QDesktopServices,
    QFont,
    QGuiApplication,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPixmap,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSplitter,
    QStackedWidget,
    QTabBar,
    QTabWidget,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from ..capture import (
    capture_region,
    capture_virtual_screen,
    flush_dwm,
    set_window_transitions_disabled,
)
from ..capture_archive import (
    SavedCaptureBundle,
    clear_auto_captures,
    get_auto_capture_stats,
    prune_auto_captures,
    resolve_capture_save_dir,
    save_capture_pair,
)
from ..config import (
    DEFAULT_EDGE_VOICE_ID,
    AppConfig,
    CaptureRegion,
    ColorFilterRule,
    HotkeySettings,
    ImageFilterSettings,
    delete_named_preset,
    format_rgb_hex,
    get_default_config_path,
    get_presets_dir,
    list_named_presets,
    load_config_strict,
    load_named_preset,
    save_config,
    save_named_preset,
    validate_preset_name,
)
from ..edge_voices import EdgeVoiceEntry, load_edge_voices
from ..hotkeys import GlobalHotkeyManager
from ..image_processing import process_image, sample_pixel_rgb
from ..ocr import OcrLanguageInfo, OcrResult
from ..tts import VoiceInfo
from ..worker import WinRTWorker
from .color_pill import ColorFilterHoverPopup, ColorPillWidget, FlowLayout
from .color_rule_editor import ColorRuleEditorWindow
from .overlay import RegionSelectorOverlay, pil_to_qpixmap
from .scrub_spinbox import ScrubLabel, ScrubSpinBox
from .tray import TrayController
from .voice_browser_dialog import EdgeVoiceBrowserDialog

DARK_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #0f172a;
    color: #e2e8f0;
    font-family: "Segoe UI", "Microsoft JhengHei UI", sans-serif;
    font-size: 13px;
}
QGroupBox {
    border: 1px solid #334155;
    border-radius: 8px;
    margin-top: 10px;
    padding: 10px;
    font-weight: 600;
    color: #f8fafc;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 6px;
}
QPushButton {
    background-color: #1e293b;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 6px 12px;
    color: #f1f5f9;
}
QPushButton:hover {
    background-color: #334155;
    border-color: #475569;
}
QPushButton:pressed {
    background-color: #0f172a;
}
QPushButton:checked {
    background-color: #0284c7;
    border-color: #38bdf8;
    color: #ffffff;
}
QPushButton#primaryBtn {
    background-color: #2563eb;
    border-color: #3b82f6;
    color: #ffffff;
    font-weight: 600;
}
QPushButton#primaryBtn:hover {
    background-color: #1d4ed8;
}
QPushButton#dangerBtn {
    background-color: #7f1d1d;
    border-color: #991b1b;
    color: #fecaca;
}
QPushButton#dangerBtn:hover {
    background-color: #991b1b;
}
QPushButton#quitBtn {
    background-color: #dc2626;
    border: 1px solid #ef4444;
    color: #ffffff;
    font-weight: 700;
    padding: 6px 14px;
}
QPushButton#quitBtn:hover {
    background-color: #b91c1c;
    border-color: #f87171;
}
QPushButton#quitBtn:pressed {
    background-color: #991b1b;
}
QPushButton#chipDelBtn {
    padding: 1px 5px;
    border-radius: 4px;
    font-size: 11px;
    background-color: #1e293b;
    border: 1px solid #475569;
}
QPushButton#chipDelBtn:hover {
    background-color: #991b1b;
    border-color: #ef4444;
    color: #ffffff;
}
QComboBox, QLineEdit, QPlainTextEdit, QKeySequenceEdit, QSpinBox {
    background-color: #1e293b;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 5px 8px;
    color: #f8fafc;
}
QSpinBox {
    padding: 3px 6px;
}
QSpinBox QLineEdit {
    border: none;
    border-radius: 0px;
    background: transparent;
    padding: 0px;
    margin: 0px;
}
QSpinBox:disabled {
    color: #64748b;
    background-color: #0f172a;
    border-color: #1e293b;
}
QSpinBox:disabled QLineEdit {
    color: #64748b;
    background: transparent;
}
QComboBox:focus, QLineEdit:focus, QPlainTextEdit:focus, QKeySequenceEdit:focus, QSpinBox:focus {
    border-color: #38bdf8;
}
QFrame#colorParamCard {
    background-color: #111c30;
    border: 1px solid #334155;
    border-radius: 6px;
}
QTabWidget::pane {
    border: 1px solid #334155;
    border-radius: 8px;
    padding: 6px;
    background-color: #0f172a;
}
QTabBar::tab {
    background-color: #1e293b;
    color: #94a3b8;
    border: 1px solid #334155;
    border-bottom: none;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    padding: 7px 12px;
    margin-right: 4px;
}
QTabBar::tab:selected {
    background-color: #2563eb;
    color: #ffffff;
    font-weight: 600;
}
QTabBar#previewTabBar::tab {
    background-color: #1e293b;
    color: #94a3b8;
    border: 1px solid #334155;
    border-bottom: none;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    padding: 6px 14px;
    margin-right: 3px;
}
QTabBar#previewTabBar::tab:hover:!selected {
    background-color: #273549;
    color: #e2e8f0;
}
QTabBar#previewTabBar::tab:selected {
    background-color: #0284c7;
    border-color: #38bdf8;
    color: #ffffff;
    font-weight: 600;
}
QFrame#previewFrame {
    border: 1px solid #334155;
    border-radius: 6px;
    background-color: #0b1220;
}
QSlider::groove:horizontal {
    height: 6px;
    background: #334155;
    border-radius: 3px;
}
QSlider::handle:horizontal {
    background: #38bdf8;
    width: 14px;
    margin: -4px 0;
    border-radius: 7px;
}
QLabel#hintLabel {
    color: #94a3b8;
    font-size: 12px;
}
QLabel#regionBadge {
    background-color: #1e293b;
    border: 1px solid #334155;
    border-radius: 6px;
    padding: 4px 10px;
    color: #cbd5e1;
}
QStatusBar {
    background-color: #1e293b;
    color: #cbd5e1;
    border-top: 1px solid #334155;
}
"""


class _WorkerSignalBridge(QObject):
    """Marshals background WinRTWorker callbacks safely onto the Qt main thread."""

    capabilities_loaded = Signal(object, object)
    preview_ready = Signal(object, object)
    ocr_finished = Signal(object)
    tts_started = Signal(str)
    tts_status = Signal(str)
    tts_finished = Signal()
    worker_error = Signal(str)
    mp3_saved = Signal(str)
    mp3_save_error = Signal(str)


class MagnifierLoupe(QWidget):
    """Floating pixel-level magnifier popup used during eyedropper color picking."""

    GRID_CELLS = 15  # Odd number so there is an exact center pixel (7, 7)
    ZOOM = 10  # 10x pixel enlargement -> 150x150 magnified area

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(
            parent,
            Qt.WindowType.ToolTip
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        self._view_size = self.GRID_CELLS * self.ZOOM  # 150
        self._info_height = 36
        self._pad = 4
        self.setFixedSize(
            self._view_size + self._pad * 2,
            self._view_size + self._info_height + self._pad * 2,
        )
        self._patch_pixmap: QPixmap | None = None
        self._center_rgb: tuple[int, int, int] = (255, 255, 255)
        self._pixel_xy: tuple[int, int] = (0, 0)

    def update_sample(
        self,
        image: Image.Image,
        img_x: int,
        img_y: int,
        global_cursor: QPoint,
    ) -> None:
        """Crop a 15x15 pixel region around (img_x, img_y) and position near cursor."""
        rgb_img = image.convert("RGB")
        half = self.GRID_CELLS // 2
        patch = Image.new("RGB", (self.GRID_CELLS, self.GRID_CELLS), (15, 23, 42))

        src_left = max(0, img_x - half)
        src_top = max(0, img_y - half)
        src_right = min(rgb_img.width, img_x + half + 1)
        src_bottom = min(rgb_img.height, img_y + half + 1)

        if src_right > src_left and src_bottom > src_top:
            cropped = rgb_img.crop((src_left, src_top, src_right, src_bottom))
            dst_x = src_left - (img_x - half)
            dst_y = src_top - (img_y - half)
            patch.paste(cropped, (dst_x, dst_y))

        self._patch_pixmap = pil_to_qpixmap(patch)
        self._center_rgb = sample_pixel_rgb(rgb_img, img_x, img_y)
        self._pixel_xy = (img_x, img_y)

        # Position slightly offset from cursor, flipping if near screen edges
        offset = 22
        tx = global_cursor.x() + offset
        ty = global_cursor.y() + offset
        screen = QGuiApplication.screenAt(global_cursor) or QGuiApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            if tx + self.width() > geo.right():
                tx = global_cursor.x() - self.width() - offset
            if ty + self.height() > geo.bottom():
                ty = global_cursor.y() - self.height() - offset
        self.move(tx, ty)
        if not self.isVisible():
            self.show()
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#0f172a"))
        painter.setPen(QPen(QColor("#38bdf8"), 2))
        painter.drawRect(self.rect().adjusted(1, 1, -1, -1))

        view_rect = QRect(self._pad, self._pad, self._view_size, self._view_size)
        if self._patch_pixmap is not None:
            # Nearest-neighbor scaling keeps every individual character pixel sharp
            scaled = self._patch_pixmap.scaled(
                self._view_size,
                self._view_size,
                Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.FastTransformation,
            )
            painter.drawPixmap(view_rect.topLeft(), scaled)

        # Subtle pixel grid
        painter.setPen(QPen(QColor(255, 255, 255, 35), 1))
        for i in range(1, self.GRID_CELLS):
            x = self._pad + i * self.ZOOM
            y = self._pad + i * self.ZOOM
            painter.drawLine(x, self._pad, x, self._pad + self._view_size)
            painter.drawLine(self._pad, y, self._pad + self._view_size, y)

        # Highlight exact center pixel
        half = self.GRID_CELLS // 2
        cx = self._pad + half * self.ZOOM
        cy = self._pad + half * self.ZOOM
        painter.setPen(QPen(QColor("#000000"), 2))
        painter.drawRect(cx - 1, cy - 1, self.ZOOM + 2, self.ZOOM + 2)
        painter.setPen(QPen(QColor("#ef4444"), 2))
        painter.drawRect(cx, cy, self.ZOOM, self.ZOOM)

        # Bottom info strip with color swatch + RGB text
        info_y = self._pad + self._view_size + 4
        r, g, b = self._center_rgb
        swatch = QRect(self._pad + 4, info_y + 4, 20, 20)
        painter.fillRect(swatch, QColor(r, g, b))
        painter.setPen(QPen(QColor("#94a3b8"), 1))
        painter.drawRect(swatch)

        painter.setPen(QColor("#f8fafc"))
        font = QFont("Consolas", 9, QFont.Weight.DemiBold)
        painter.setFont(font)
        text_rect = QRect(
            self._pad + 30,
            info_y,
            self._view_size - 32,
            self._info_height - 4,
        )
        painter.drawText(
            text_rect,
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            f"RGB({r},{g},{b})\n({self._pixel_xy[0]}, {self._pixel_xy[1]})",
        )


class ImagePreviewWidget(QLabel):
    """Aspect-ratio preserving image preview with magnifier-assisted eyedropper."""

    color_picked = Signal(int, int, int)
    eyedropper_canceled = Signal()

    def __init__(self, placeholder: str, parent: QWidget | None = None) -> None:
        super().__init__(placeholder, parent)
        self._placeholder = placeholder
        self._pil_image: Image.Image | None = None
        self._pixmap: QPixmap | None = None
        self._eyedropper_enabled = False
        self._scaled_size: tuple[int, int] = (0, 0)
        self._loupe = MagnifierLoupe()

        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(180, 110)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setMouseTracking(True)
        self.setStyleSheet(
            "background-color: #020617; border: 1px dashed #334155; "
            "border-radius: 6px; color: #64748b;"
        )

    def set_pil_image(self, image: Image.Image | None) -> None:
        self._pil_image = image
        if image is None:
            self._pixmap = None
            self._scaled_size = (0, 0)
            self._loupe.hide()
            self.setPixmap(QPixmap())
            self.setText(self._placeholder)
            return
        self._pixmap = pil_to_qpixmap(image)
        self._update_scaled_pixmap()

    def set_eyedropper_enabled(self, enabled: bool) -> None:
        self._eyedropper_enabled = enabled
        self.setCursor(
            Qt.CursorShape.CrossCursor if enabled else Qt.CursorShape.ArrowCursor
        )
        if not enabled:
            self._loupe.hide()

    def _map_widget_pos_to_image(self, pos_x: float, pos_y: float) -> tuple[int, int] | None:
        if (
            self._pil_image is None
            or self._scaled_size[0] <= 0
            or self._scaled_size[1] <= 0
        ):
            return None
        sw, sh = self._scaled_size
        ox = (self.width() - sw) / 2.0
        oy = (self.height() - sh) / 2.0
        px = pos_x - ox
        py = pos_y - oy
        if 0 <= px < sw and 0 <= py < sh:
            img_x = min(self._pil_image.width - 1, int(px * self._pil_image.width / sw))
            img_y = min(self._pil_image.height - 1, int(py * self._pil_image.height / sh))
            return (img_x, img_y)
        return None

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        self._update_scaled_pixmap()

    def _update_scaled_pixmap(self) -> None:
        if self._pixmap is None or self._pixmap.isNull():
            return
        avail = self.size()
        target_w = max(1, avail.width() - 8)
        target_h = max(1, avail.height() - 8)
        scaled = self._pixmap.scaled(
            target_w,
            target_h,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self._scaled_size = (scaled.width(), scaled.height())
        self.setPixmap(scaled)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._eyedropper_enabled and self._pil_image is not None:
            coords = self._map_widget_pos_to_image(
                event.position().x(), event.position().y()
            )
            if coords is not None:
                self._loupe.update_sample(
                    self._pil_image,
                    coords[0],
                    coords[1],
                    event.globalPosition().toPoint(),
                )
            else:
                self._loupe.hide()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event: QEvent) -> None:
        self._loupe.hide()
        super().leaveEvent(event)

    def hideEvent(self, event) -> None:  # type: ignore[override]
        self._loupe.hide()
        super().hideEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if self._eyedropper_enabled:
            if event.button() == Qt.MouseButton.RightButton:
                self._loupe.hide()
                self.eyedropper_canceled.emit()
                return
            if event.button() == Qt.MouseButton.LeftButton and self._pil_image is not None:
                coords = self._map_widget_pos_to_image(
                    event.position().x(), event.position().y()
                )
                if coords is not None:
                    r, g, b = sample_pixel_rgb(self._pil_image, coords[0], coords[1])
                    self.color_picked.emit(r, g, b)
                    return
        super().mousePressEvent(event)


class MainWindow(QMainWindow):
    """Main desktop UI for configuring OCR/TTS/filters/hotkeys and running captures."""

    DRAG_LIVE_UPDATE_INTERVAL_MS = 500

    def __init__(
        self,
        config: AppConfig,
        worker: WinRTWorker,
        hotkey_manager: GlobalHotkeyManager,
        tray: TrayController,
        config_path: Path | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._config_path = config_path
        self._config_dir = (
            config_path.parent
            if config_path is not None
            else get_default_config_path().parent
        )
        self._worker = worker
        self._hotkey_manager = hotkey_manager
        self._tray = tray

        self._raw_image: Image.Image | None = None
        self._processed_image: Image.Image | None = None
        self._last_ocr_result: OcrResult | None = None
        self._pending_auto_save_ctx: tuple[Image.Image, Image.Image, ImageFilterSettings] | None = None
        self._active_overlay: RegionSelectorOverlay | None = None
        self._overlay_pending = False
        self._restore_after_overlay = False
        self._tray_hint_shown = False
        self._force_quit = False
        self._updating_ui = False
        self._eyedropper_replace_rule_id: str | None = None
        self._disabled_all_snapshot: set[str] | None = None
        self._open_editors: dict[str, ColorRuleEditorWindow] = {}
        self._pill_widgets: dict[str, ColorPillWidget] = {}
        self._pending_hover_rule_id: str | None = None
        self._pending_hover_anchor: QWidget | None = None

        self._winrt_voices: list[VoiceInfo] = []
        self._edge_voices, _edge_warn = load_edge_voices(self._config_dir)
        self._edge_catalog: list[dict[str, str]] | None = None
        self._is_speaking = False
        self._is_paused = False
        self._is_saving_mp3 = False

        self._bridge = _WorkerSignalBridge(self)
        self._bridge.capabilities_loaded.connect(self._on_capabilities_loaded)
        self._bridge.preview_ready.connect(self._on_async_preview_ready)
        self._bridge.ocr_finished.connect(self._on_ocr_finished)
        self._bridge.tts_started.connect(self._on_tts_started)
        self._bridge.tts_status.connect(self._on_tts_status)
        self._bridge.tts_finished.connect(self._on_tts_finished)
        self._bridge.worker_error.connect(self._on_worker_error)
        self._bridge.mp3_saved.connect(self._on_mp3_saved)
        self._bridge.mp3_save_error.connect(self._on_mp3_save_error)

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(300)
        self._save_timer.timeout.connect(self._persist_config_now)

        self._drag_dirty = False
        self._drag_throttle_timer = QTimer(self)
        self._drag_throttle_timer.setSingleShot(False)
        self._drag_throttle_timer.setInterval(self.DRAG_LIVE_UPDATE_INTERVAL_MS)
        self._drag_throttle_timer.timeout.connect(self._on_drag_throttle_tick)

        self._preview_debounce_timer = QTimer(self)
        self._preview_debounce_timer.setSingleShot(True)
        self._preview_debounce_timer.setInterval(100)
        self._preview_debounce_timer.timeout.connect(
            lambda: self._submit_async_filter(run_ocr=False)
        )

        self._ocr_debounce_timer = QTimer(self)
        self._ocr_debounce_timer.setSingleShot(True)
        self._ocr_debounce_timer.setInterval(300)
        self._ocr_debounce_timer.timeout.connect(self._run_debounced_silent_ocr)

        self._hover_timer = QTimer(self)
        self._hover_timer.setSingleShot(True)
        self._hover_timer.setInterval(140)
        self._hover_timer.timeout.connect(self._show_pending_hover_preview)
        self._hover_popup = ColorFilterHoverPopup(self)

        self.setWindowTitle("Win11 截圖 OCR + TTS（Edge 神經語音 / WinRT 離線）")
        self.resize(1120, 720)
        self.setMinimumSize(880, 580)
        self.setStyleSheet(DARK_STYLESHEET)

        self._build_ui()
        self._ctrl_tab_shortcut = QShortcut(QKeySequence("Ctrl+Tab"), self)
        self._ctrl_tab_shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
        self._ctrl_tab_shortcut.activated.connect(self._toggle_single_preview_tab)

        self._load_config_into_ui()
        self._load_default_test_image()
        self._connect_external_signals()
        self._apply_hotkeys(show_status=False)
        self.refresh_capabilities()

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        root = QWidget(self)
        self.setCentralWidget(root)
        main_layout = QVBoxLayout(root)
        main_layout.setContentsMargins(12, 12, 12, 8)
        main_layout.setSpacing(10)

        # Top Quick Action Bar
        top_bar = QHBoxLayout()
        top_bar.setSpacing(8)

        self._btn_capture = QPushButton("框選截圖並朗讀")
        self._btn_capture.setObjectName("primaryBtn")
        self._btn_capture.clicked.connect(
            lambda: self.start_interactive_capture(hide_main_window=True)
        )
        top_bar.addWidget(self._btn_capture)

        self._btn_set_default = QPushButton("設定預設區域")
        self._btn_set_default.clicked.connect(
            lambda: self.start_set_default_region(hide_main_window=True)
        )
        top_bar.addWidget(self._btn_set_default)

        self._btn_cap_default = QPushButton("擷取預設區域並朗讀")
        self._btn_cap_default.clicked.connect(self.capture_default_and_read)
        top_bar.addWidget(self._btn_cap_default)

        self._btn_pause_tts = QPushButton("暫停")
        self._btn_pause_tts.setEnabled(False)
        self._btn_pause_tts.clicked.connect(self.toggle_pause_speaking)
        top_bar.addWidget(self._btn_pause_tts)

        self._btn_stop_tts = QPushButton("停止朗讀")
        self._btn_stop_tts.setObjectName("dangerBtn")
        self._btn_stop_tts.clicked.connect(self.stop_speaking)
        top_bar.addWidget(self._btn_stop_tts)

        top_bar.addStretch(1)

        self._lbl_default_region = QLabel("預設區域：尚未設定")
        self._lbl_default_region.setObjectName("regionBadge")
        top_bar.addWidget(self._lbl_default_region)

        self._btn_hide_tray = QPushButton("隱藏到系統匣")
        self._btn_hide_tray.clicked.connect(self.hide_to_tray)
        top_bar.addWidget(self._btn_hide_tray)

        self._btn_quit_app = QPushButton("關閉")
        self._btn_quit_app.setObjectName("quitBtn")
        self._btn_quit_app.setToolTip("完全結束程式（不會縮小到系統匣）")
        self._btn_quit_app.clicked.connect(self.quit_application)
        top_bar.addWidget(self._btn_quit_app)

        main_layout.addLayout(top_bar)

        # Center Splitter:
        # Left panel takes extra space on maximize; right panel is user-resizable up to 40% window width.
        self._main_splitter = QSplitter(Qt.Orientation.Horizontal)
        self._left_panel = self._build_left_panel()
        self._right_tabs = self._build_right_tabs()
        self._right_tabs.setMinimumWidth(380)
        self._right_tabs.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding
        )
        self._update_right_panel_max_width()

        self._main_splitter.addWidget(self._left_panel)
        self._main_splitter.addWidget(self._right_tabs)
        self._main_splitter.setStretchFactor(0, 1)
        self._main_splitter.setStretchFactor(1, 0)
        self._main_splitter.setCollapsible(0, False)
        self._main_splitter.setCollapsible(1, False)
        self._main_splitter.setSizes([700, 400])
        main_layout.addWidget(self._main_splitter, stretch=1)

        self._update_ready_status()

    def _build_left_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 6, 0)
        layout.setSpacing(10)

        # Filter Settings Group (always uses unified custom RGB/HSV color filter)
        filter_group = QGroupBox("影像濾鏡：保留自訂顏色文字 (RGB/HSV)")
        fg_layout = QVBoxLayout(filter_group)
        fg_layout.setSpacing(6)

        color_ctrl_row = QHBoxLayout()
        color_ctrl_row.setSpacing(6)
        self._lbl_color_count = QLabel("已保留顏色（啟用 1 / 共 1 色）：")
        color_ctrl_row.addWidget(self._lbl_color_count)

        self._btn_eyedropper = QPushButton("點原圖吸色（放大鏡）")
        self._btn_eyedropper.setCheckable(True)
        self._btn_eyedropper.toggled.connect(self._on_eyedropper_toggled)
        color_ctrl_row.addWidget(self._btn_eyedropper)

        self._btn_add_color = QPushButton("＋ 新增顏色...")
        self._btn_add_color.clicked.connect(self._add_color_via_dialog)
        color_ctrl_row.addWidget(self._btn_add_color)

        self._btn_toggle_all_colors = QPushButton("停用")
        self._btn_toggle_all_colors.setMinimumWidth(68)
        self._btn_toggle_all_colors.clicked.connect(self.toggle_disable_or_restore_all)
        color_ctrl_row.addWidget(self._btn_toggle_all_colors)

        self._btn_clear_colors = QPushButton("清空")
        self._btn_clear_colors.clicked.connect(self._clear_target_colors)
        color_ctrl_row.addWidget(self._btn_clear_colors)
        color_ctrl_row.addStretch(1)
        fg_layout.addLayout(color_ctrl_row)

        self._pills_scroll = QScrollArea()
        self._pills_scroll.setWidgetResizable(True)
        self._pills_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._pills_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self._pills_scroll.setMinimumHeight(44)
        self._pills_scroll.setMaximumHeight(118)
        self._pills_scroll.setStyleSheet(
            "QScrollArea { background-color: #0b1220; border: 1px solid #1e293b; "
            "border-radius: 6px; }"
        )

        self._color_chips_widget = QWidget()
        self._color_chips_widget.setStyleSheet("background: transparent;")
        self._color_flow = FlowLayout(
            self._color_chips_widget, margin=6, h_spacing=6, v_spacing=6
        )
        self._pills_scroll.setWidget(self._color_chips_widget)
        fg_layout.addWidget(self._pills_scroll)

        pill_hint = QLabel(
            "提示：左鍵點擊編輯（可多開）｜中鍵啟用/停用｜右鍵選單（複製/移除）｜懸停預覽（按 Alt 切換 Before/After）"
        )
        pill_hint.setObjectName("hintLabel")
        pill_hint.setStyleSheet("color: #94a3b8; font-size: 11px;")
        fg_layout.addWidget(pill_hint)
        layout.addWidget(filter_group)

        # Image Previews Group with browser-style tab bar
        preview_group = QGroupBox("截圖預覽（即時對比）")
        pg_layout = QVBoxLayout(preview_group)
        pg_layout.setSpacing(0)

        # Browser-style TabBar + action buttons on the same strip
        tab_strip = QHBoxLayout()
        tab_strip.setContentsMargins(0, 0, 0, 0)
        tab_strip.setSpacing(8)

        self._preview_tab_bar = QTabBar()
        self._preview_tab_bar.setObjectName("previewTabBar")
        self._preview_tab_bar.setDrawBase(False)
        self._preview_tab_bar.setExpanding(False)
        for label, mode_key, tip in (
            ("上下對比", "vertical", "上下並排對比（適合橫向字幕）"),
            ("左右對比", "horizontal", "左右並排對比"),
            (
                "僅顯示原始截圖",
                "raw_only",
                "僅顯示原始截圖（可按 Ctrl+Tab 切換至處理後截圖）",
            ),
            (
                "僅顯示處理後截圖",
                "processed_only",
                "僅顯示處理後截圖（可按 Ctrl+Tab 切換至原始截圖）",
            ),
        ):
            tab_idx = self._preview_tab_bar.addTab(label)
            self._preview_tab_bar.setTabData(tab_idx, mode_key)
            self._preview_tab_bar.setTabToolTip(tab_idx, tip)
        self._preview_tab_bar.currentChanged.connect(self._on_preview_layout_changed)
        tab_strip.addWidget(self._preview_tab_bar)

        tab_strip.addStretch(1)

        self._btn_load_image = QPushButton("載入圖片測試...")
        self._btn_load_image.clicked.connect(self._load_test_image)
        tab_strip.addWidget(self._btn_load_image)

        self._btn_re_ocr = QPushButton("用目前濾鏡重新 OCR")
        self._btn_re_ocr.clicked.connect(self._rerun_ocr_on_current_image)
        tab_strip.addWidget(self._btn_re_ocr)
        pg_layout.addLayout(tab_strip)

        # Framed preview content directly attached below browser-style tabs
        preview_frame = QFrame()
        preview_frame.setObjectName("previewFrame")
        frame_layout = QVBoxLayout(preview_frame)
        frame_layout.setContentsMargins(8, 8, 8, 8)
        frame_layout.setSpacing(6)

        # Raw + Processed preview splitter (switches seamlessly between 4 layouts)
        self._preview_splitter = QSplitter(Qt.Orientation.Vertical)

        self._raw_container = QWidget()
        raw_col = QVBoxLayout(self._raw_container)
        raw_col.setContentsMargins(0, 0, 0, 0)
        raw_col.setSpacing(4)
        self._lbl_raw_title = QLabel("原始截圖")
        self._lbl_raw_title.setObjectName("hintLabel")
        raw_col.addWidget(self._lbl_raw_title)
        self._preview_raw = ImagePreviewWidget("尚無截圖")
        self._preview_raw.color_picked.connect(self._on_color_picked_from_preview)
        self._preview_raw.eyedropper_canceled.connect(
            lambda: self._btn_eyedropper.setChecked(False)
        )
        raw_col.addWidget(self._preview_raw, stretch=1)

        self._proc_container = QWidget()
        proc_col = QVBoxLayout(self._proc_container)
        proc_col.setContentsMargins(0, 0, 0, 0)
        proc_col.setSpacing(4)
        proc_title = QLabel("濾鏡處理後（送入 OCR）")
        proc_title.setObjectName("hintLabel")
        proc_col.addWidget(proc_title)
        self._preview_processed = ImagePreviewWidget("尚無預覽")
        proc_col.addWidget(self._preview_processed, stretch=1)

        self._preview_splitter.addWidget(self._raw_container)
        self._preview_splitter.addWidget(self._proc_container)
        self._preview_splitter.setStretchFactor(0, 1)
        self._preview_splitter.setStretchFactor(1, 1)
        frame_layout.addWidget(self._preview_splitter, stretch=1)

        pg_layout.addWidget(preview_frame, stretch=1)

        layout.addWidget(preview_group, stretch=1)
        return panel

    def _build_right_tabs(self) -> QTabWidget:
        tabs = QTabWidget()
        tabs.addTab(self._build_ocr_tab(), "OCR 結果")
        tabs.addTab(self._build_tts_tab(), "TTS 語音設定")
        tabs.addTab(self._build_hotkey_tray_tab(), "快捷鍵與設定")
        tabs.addTab(self._build_debug_tab(), "除錯")
        return tabs

    def _build_ocr_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)

        lang_row = QHBoxLayout()
        lang_row.addWidget(QLabel("OCR 語系："))
        self._combo_ocr_lang = QComboBox()
        self._combo_ocr_lang.addItem("自動（Windows 系統設定語言）", "")
        self._combo_ocr_lang.currentIndexChanged.connect(self._on_ocr_setting_changed)
        lang_row.addWidget(self._combo_ocr_lang, stretch=1)

        btn_refresh = QPushButton("重新整理")
        btn_refresh.clicked.connect(self.refresh_capabilities)
        lang_row.addWidget(btn_refresh)
        layout.addLayout(lang_row)

        self._chk_clean_cjk = QCheckBox("自動移除中／日文字間的多餘空白（建議開啟）")
        self._chk_clean_cjk.toggled.connect(self._on_ocr_setting_changed)
        layout.addWidget(self._chk_clean_cjk)

        layout.addWidget(QLabel("辨識文字結果（可手動編輯後重新朗讀）："))
        self._txt_ocr_result = QPlainTextEdit()
        self._txt_ocr_result.setPlaceholderText("截圖後 OCR 辨識出的文字會顯示在這裡...")
        layout.addWidget(self._txt_ocr_result, stretch=1)

        action_row = QHBoxLayout()
        btn_speak_text = QPushButton("朗讀目前文字")
        btn_speak_text.setObjectName("primaryBtn")
        btn_speak_text.clicked.connect(self._speak_ocr_textbox)
        action_row.addWidget(btn_speak_text)

        btn_copy = QPushButton("複製文字")
        btn_copy.clicked.connect(self._copy_ocr_text)
        action_row.addWidget(btn_copy)

        self._btn_save_mp3 = QPushButton("儲存 MP3...")
        self._btn_save_mp3.setToolTip(
            "使用 Edge TTS 將目前文字匯出為 MP3（命中快取時將直接寫出）"
        )
        self._btn_save_mp3.clicked.connect(self._save_ocr_mp3_dialog)
        action_row.addWidget(self._btn_save_mp3)

        btn_clear = QPushButton("清除")
        btn_clear.clicked.connect(self._txt_ocr_result.clear)
        action_row.addWidget(btn_clear)
        action_row.addStretch(1)
        layout.addLayout(action_row)
        return tab

    def _build_tts_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)

        form = QFormLayout()
        form.setSpacing(10)

        self._combo_tts_engine = QComboBox()
        self._combo_tts_engine.addItem(
            "Microsoft Edge 線上神經語音 (Edge TTS)", "edge"
        )
        self._combo_tts_engine.addItem("Windows 11 本機離線語音 (WinRT)", "winrt")
        self._combo_tts_engine.currentIndexChanged.connect(self._on_tts_engine_changed)
        form.addRow("語音引擎：", self._combo_tts_engine)

        voice_row = QHBoxLayout()
        self._combo_voice = QComboBox()
        self._combo_voice.currentIndexChanged.connect(self._on_tts_setting_changed)
        voice_row.addWidget(self._combo_voice, stretch=1)

        self._btn_browse_edge_voices = QPushButton("＋ 新增語音...")
        self._btn_browse_edge_voices.setToolTip(
            "瀏覽並試聽超過 300 種 Microsoft Edge 神經語音"
        )
        self._btn_browse_edge_voices.clicked.connect(self._open_edge_voice_browser)
        voice_row.addWidget(self._btn_browse_edge_voices)

        self._btn_refresh_voices = QPushButton("重新整理")
        self._btn_refresh_voices.clicked.connect(self.refresh_capabilities)
        voice_row.addWidget(self._btn_refresh_voices)
        form.addRow("預設語音：", voice_row)

        # Rate: 50..300 -> 0.5x..3.0x
        self._slider_rate, self._lbl_rate = self._make_slider(50, 300, 100, "1.00x")
        self._slider_rate.valueChanged.connect(self._on_tts_setting_changed)
        form.addRow("語速：", self._wrap_slider(self._slider_rate, self._lbl_rate))

        # Pitch: 50..200 -> 0.50..2.00
        self._slider_pitch, self._lbl_pitch = self._make_slider(50, 200, 100, "1.00")
        self._slider_pitch.valueChanged.connect(self._on_tts_setting_changed)
        form.addRow("音調：", self._wrap_slider(self._slider_pitch, self._lbl_pitch))

        # Volume: 0..100 -> 0%..100%
        self._slider_volume, self._lbl_volume = self._make_slider(0, 100, 100, "100%")
        self._slider_volume.valueChanged.connect(self._on_tts_setting_changed)
        form.addRow("音量：", self._wrap_slider(self._slider_volume, self._lbl_volume))

        layout.addLayout(form)

        self._lbl_tts_engine_hint = QLabel("")
        self._lbl_tts_engine_hint.setObjectName("hintLabel")
        self._lbl_tts_engine_hint.setWordWrap(True)
        layout.addWidget(self._lbl_tts_engine_hint)

        self._chk_auto_speak = QCheckBox("截圖 OCR 完成後自動以預設語音朗讀")
        self._chk_auto_speak.toggled.connect(self._on_tts_setting_changed)
        layout.addWidget(self._chk_auto_speak)

        self._chk_interrupt = QCheckBox("新朗讀開始時自動中斷上一句")
        self._chk_interrupt.toggled.connect(self._on_tts_setting_changed)
        layout.addWidget(self._chk_interrupt)

        # Test TTS Box
        test_group = QGroupBox("語音試聽")
        test_layout = QVBoxLayout(test_group)
        self._txt_tts_test = QLineEdit("你好，這是語音朗讀測試。")
        test_layout.addWidget(self._txt_tts_test)

        test_btns = QHBoxLayout()
        btn_test_speak = QPushButton("測試朗讀")
        btn_test_speak.setObjectName("primaryBtn")
        btn_test_speak.clicked.connect(self._test_speak)
        test_btns.addWidget(btn_test_speak)

        self._btn_test_pause = QPushButton("暫停")
        self._btn_test_pause.setEnabled(False)
        self._btn_test_pause.clicked.connect(self.toggle_pause_speaking)
        test_btns.addWidget(self._btn_test_pause)

        btn_test_stop = QPushButton("停止朗讀")
        btn_test_stop.setObjectName("dangerBtn")
        btn_test_stop.clicked.connect(self.stop_speaking)
        test_btns.addWidget(btn_test_stop)
        test_btns.addStretch(1)
        test_layout.addLayout(test_btns)
        layout.addWidget(test_group)

        layout.addStretch(1)
        return tab

    def _build_hotkey_tray_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)

        hk_group = QGroupBox("全域快捷鍵設定（縮小到系統匣時同樣有效）")
        hk_layout = QVBoxLayout(hk_group)
        form = QFormLayout()

        self._hk_capture = self._make_key_edit()
        self._hk_set_default = self._make_key_edit()
        self._hk_cap_default = self._make_key_edit()
        self._hk_stop = self._make_key_edit()

        form.addRow("1. 框選截圖並朗讀：", self._hk_capture)
        form.addRow("2. 設定預設區域：", self._hk_set_default)
        form.addRow("3. 擷取預設區域：", self._hk_cap_default)
        form.addRow("4. 停止目前朗讀：", self._hk_stop)
        hk_layout.addLayout(form)

        hk_btns = QHBoxLayout()
        btn_apply_hk = QPushButton("套用快捷鍵")
        btn_apply_hk.setObjectName("primaryBtn")
        btn_apply_hk.clicked.connect(lambda: self._apply_hotkeys(show_status=True))
        hk_btns.addWidget(btn_apply_hk)

        btn_reset_hk = QPushButton("還原預設值")
        btn_reset_hk.clicked.connect(self._reset_default_hotkeys)
        hk_btns.addWidget(btn_reset_hk)
        hk_btns.addStretch(1)
        hk_layout.addLayout(hk_btns)

        self._lbl_hk_status = QLabel("")
        self._lbl_hk_status.setObjectName("hintLabel")
        self._lbl_hk_status.setWordWrap(True)
        hk_layout.addWidget(self._lbl_hk_status)
        layout.addWidget(hk_group)

        tray_group = QGroupBox("系統匣與區域")
        tray_layout = QVBoxLayout(tray_group)
        self._chk_min_to_tray = QCheckBox("點擊視窗右上角關閉 (X) 時縮小到系統匣")
        self._chk_min_to_tray.toggled.connect(self._on_tray_setting_changed)
        tray_layout.addWidget(self._chk_min_to_tray)

        self._chk_start_min = QCheckBox("程式啟動時直接隱藏到系統匣")
        self._chk_start_min.toggled.connect(self._on_tray_setting_changed)
        tray_layout.addWidget(self._chk_start_min)

        btn_clear_region = QPushButton("清除已設定的預設截圖區域")
        btn_clear_region.clicked.connect(self._clear_default_region)
        tray_layout.addWidget(btn_clear_region, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(tray_group)

        # System-managed Named Presets (Save / Load) Group
        preset_group = QGroupBox("保存設定／載入設定（預設集）")
        preset_layout = QVBoxLayout(preset_group)
        preset_layout.setSpacing(8)

        save_row = QHBoxLayout()
        save_row.setSpacing(6)
        self._edit_preset_name = QLineEdit()
        self._edit_preset_name.setPlaceholderText("輸入設定名稱（例如：遊戲A、動畫字幕）")
        self._edit_preset_name.returnPressed.connect(self._on_save_preset_clicked)
        save_row.addWidget(self._edit_preset_name, stretch=1)

        self._btn_save_preset = QPushButton("保存設定")
        self._btn_save_preset.setObjectName("primaryBtn")
        self._btn_save_preset.clicked.connect(self._on_save_preset_clicked)
        save_row.addWidget(self._btn_save_preset)
        preset_layout.addLayout(save_row)

        load_row = QHBoxLayout()
        load_row.setSpacing(6)
        self._combo_presets = QComboBox()
        load_row.addWidget(self._combo_presets, stretch=1)

        self._btn_load_preset = QPushButton("載入設定")
        self._btn_load_preset.clicked.connect(self._on_load_preset_clicked)
        load_row.addWidget(self._btn_load_preset)

        self._btn_delete_preset = QPushButton("刪除")
        self._btn_delete_preset.setObjectName("dangerBtn")
        self._btn_delete_preset.setToolTip("刪除下拉選單中選取的已保存設定")
        self._btn_delete_preset.clicked.connect(self._on_delete_preset_clicked)
        load_row.addWidget(self._btn_delete_preset)
        preset_layout.addLayout(load_row)

        presets_dir = get_presets_dir(self._config_dir)
        self._lbl_preset_dir_hint = QLabel(f"系統固定保存目錄：{presets_dir}")
        self._lbl_preset_dir_hint.setObjectName("hintLabel")
        self._lbl_preset_dir_hint.setWordWrap(True)
        self._lbl_preset_dir_hint.setToolTip(str(presets_dir))
        preset_layout.addWidget(self._lbl_preset_dir_hint)
        layout.addWidget(preset_group)

        # Export / Import Config Group
        cfg_group = QGroupBox("設定檔匯出／匯入")
        cfg_layout = QVBoxLayout(cfg_group)
        cfg_btns = QHBoxLayout()

        self._btn_export_config = QPushButton("匯出目前設定 (Export)...")
        self._btn_export_config.clicked.connect(self.export_config_dialog)
        cfg_btns.addWidget(self._btn_export_config)

        self._btn_import_config = QPushButton("匯入設定檔 (Import)...")
        self._btn_import_config.clicked.connect(self.import_config_dialog)
        cfg_btns.addWidget(self._btn_import_config)
        cfg_btns.addStretch(1)
        cfg_layout.addLayout(cfg_btns)

        cli_hint = QLabel(
            "啟動時可用指令導入：python -m win_ocr_tts --config 你的設定.json"
        )
        cli_hint.setObjectName("hintLabel")
        cli_hint.setWordWrap(True)
        cfg_layout.addWidget(cli_hint)
        layout.addWidget(cfg_group)

        layout.addStretch(1)
        scroll.setWidget(tab)
        return scroll

    def _build_debug_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)

        # 1. Manual Before/After save
        manual_group = QGroupBox("手動保存截圖（Before / After）")
        manual_layout = QVBoxLayout(manual_group)
        manual_layout.setSpacing(6)

        manual_hint = QLabel(
            "將目前的原始截圖（before.png）、濾鏡處理後截圖（after.png）以及 OCR 結果與濾鏡設定（meta.json）"
            "無損存檔。每次點擊都會彈出資料夾選擇視窗。"
        )
        manual_hint.setObjectName("hintLabel")
        manual_hint.setWordWrap(True)
        manual_layout.addWidget(manual_hint)

        manual_row = QHBoxLayout()
        self._btn_save_capture_pair = QPushButton("儲存目前截圖 (Before / After)...")
        self._btn_save_capture_pair.setObjectName("primaryBtn")
        self._btn_save_capture_pair.clicked.connect(self._save_capture_pair_dialog)
        manual_row.addWidget(self._btn_save_capture_pair)
        manual_row.addStretch(1)
        manual_layout.addLayout(manual_row)

        self._lbl_manual_save_status = QLabel("")
        self._lbl_manual_save_status.setObjectName("hintLabel")
        self._lbl_manual_save_status.setWordWrap(True)
        manual_layout.addWidget(self._lbl_manual_save_status)
        layout.addWidget(manual_group)

        # 2. Automatic bounded Before/After archiving
        auto_group = QGroupBox("自動保存（抓偶發 OCR 異常）")
        auto_layout = QVBoxLayout(auto_group)
        auto_layout.setSpacing(8)

        self._chk_auto_save_captures = QCheckBox(
            "自動保存每次截圖的 Before / After 與 OCR 結果"
        )
        self._chk_auto_save_captures.toggled.connect(
            self._on_capture_archive_setting_changed
        )
        auto_layout.addWidget(self._chk_auto_save_captures)

        limits_row = QHBoxLayout()
        limits_row.setSpacing(6)
        self._spin_auto_save_max_count = ScrubSpinBox(
            1, 1000, 50, suffix=" 筆", fast_step=10
        )
        self._spin_auto_save_max_count.valueChanged.connect(
            self._on_capture_archive_setting_changed
        )
        limits_row.addWidget(
            ScrubLabel(
                "最多保留",
                self._spin_auto_save_max_count,
                on_double_click=lambda: self._spin_auto_save_max_count.setValue(50),
            )
        )
        limits_row.addWidget(self._spin_auto_save_max_count)
        limits_row.addSpacing(10)

        self._spin_auto_save_max_mb = ScrubSpinBox(
            5, 2048, 100, suffix=" MB", fast_step=10
        )
        self._spin_auto_save_max_mb.valueChanged.connect(
            self._on_capture_archive_setting_changed
        )
        limits_row.addWidget(
            ScrubLabel(
                "空間上限",
                self._spin_auto_save_max_mb,
                on_double_click=lambda: self._spin_auto_save_max_mb.setValue(100),
            )
        )
        limits_row.addWidget(self._spin_auto_save_max_mb)
        limits_row.addStretch(1)
        auto_layout.addLayout(limits_row)

        dir_row = QHBoxLayout()
        dir_row.setSpacing(6)
        dir_row.addWidget(QLabel("保存路徑："))
        self._edit_auto_save_dir = QLineEdit()
        self._edit_auto_save_dir.setReadOnly(True)
        dir_row.addWidget(self._edit_auto_save_dir, stretch=1)
        auto_layout.addLayout(dir_row)

        dir_btn_row = QHBoxLayout()
        dir_btn_row.setSpacing(8)
        self._btn_browse_auto_save_dir = QPushButton("變更...")
        self._btn_browse_auto_save_dir.clicked.connect(self._choose_auto_save_dir)
        dir_btn_row.addWidget(self._btn_browse_auto_save_dir)

        self._btn_reset_auto_save_dir = QPushButton("預設")
        self._btn_reset_auto_save_dir.setToolTip("還原為預設自動保存路徑")
        self._btn_reset_auto_save_dir.clicked.connect(self._reset_auto_save_dir)
        dir_btn_row.addWidget(self._btn_reset_auto_save_dir)
        dir_btn_row.addStretch(1)
        auto_layout.addLayout(dir_btn_row)

        auto_actions = QHBoxLayout()
        auto_actions.setSpacing(8)
        self._btn_open_auto_save_dir = QPushButton("開啟自動保存資料夾")
        self._btn_open_auto_save_dir.clicked.connect(self._open_auto_save_dir)
        auto_actions.addWidget(self._btn_open_auto_save_dir)

        self._btn_clear_auto_captures = QPushButton("清空自動保存")
        self._btn_clear_auto_captures.setObjectName("dangerBtn")
        self._btn_clear_auto_captures.setToolTip(
            "僅刪除自動保存的 *_auto_* 檔案，不影響手動保存的截圖"
        )
        self._btn_clear_auto_captures.clicked.connect(self.clear_auto_saved_captures)
        auto_actions.addWidget(self._btn_clear_auto_captures)
        auto_actions.addStretch(1)
        auto_layout.addLayout(auto_actions)

        self._lbl_auto_save_stats = QLabel("")
        self._lbl_auto_save_stats.setObjectName("hintLabel")
        self._lbl_auto_save_stats.setWordWrap(True)
        auto_layout.addWidget(self._lbl_auto_save_stats)
        layout.addWidget(auto_group)

        # 3. Last OCR diagnostic status
        diag_group = QGroupBox("最近一次 OCR 診斷")
        diag_layout = QVBoxLayout(diag_group)
        self._lbl_debug_last_ocr = QLabel("尚未執行 OCR")
        self._lbl_debug_last_ocr.setObjectName("hintLabel")
        self._lbl_debug_last_ocr.setWordWrap(True)
        diag_layout.addWidget(self._lbl_debug_last_ocr)
        layout.addWidget(diag_group)

        layout.addStretch(1)
        return tab

    @staticmethod
    def _make_slider(
        minimum: int, maximum: int, value: int, initial_text: str | None = None
    ) -> tuple[QSlider, QLabel]:
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(minimum, maximum)
        slider.setValue(value)
        label = QLabel(initial_text if initial_text is not None else str(value))
        label.setMinimumWidth(46)
        label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return slider, label

    @staticmethod
    def _wrap_slider(slider: QSlider, label: QLabel) -> QWidget:
        box = QWidget()
        row = QHBoxLayout(box)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        row.addWidget(slider, stretch=1)
        row.addWidget(label)
        return box

    @staticmethod
    def _make_key_edit() -> QKeySequenceEdit:
        edit = QKeySequenceEdit()
        if hasattr(edit, "setMaximumSequenceLength"):
            edit.setMaximumSequenceLength(1)
        return edit

    # ------------------------------------------------------------------
    # Config Synchronization & Export / Import
    # ------------------------------------------------------------------

    def _load_config_into_ui(self) -> None:
        self._updating_ui = True
        try:
            flt = self._config.image_filter.normalized()
            self._config.image_filter = flt
            self._disabled_all_snapshot = None
            self._close_all_color_editors()
            self._rebuild_color_chips()

            self._set_preview_layout_tab(self._config.preview_layout, apply=True)

            self._chk_clean_cjk.setChecked(self._config.clean_cjk_spaces)
            ocr_idx = self._combo_ocr_lang.findData(self._config.ocr_language)
            if ocr_idx >= 0:
                self._combo_ocr_lang.setCurrentIndex(ocr_idx)

            tts = self._config.tts.normalized()
            self._config.tts = tts
            eng_idx = self._combo_tts_engine.findData(tts.engine)
            self._combo_tts_engine.setCurrentIndex(eng_idx if eng_idx >= 0 else 0)
            self._repopulate_voice_combo()
            self._slider_rate.setValue(int(round(tts.rate * 100)))
            self._lbl_rate.setText(f"{tts.rate:.2f}x")
            self._slider_pitch.setValue(int(round(tts.pitch * 100)))
            self._lbl_pitch.setText(f"{tts.pitch:.2f}")
            self._slider_volume.setValue(int(round(tts.volume * 100)))
            self._lbl_volume.setText(f"{int(round(tts.volume * 100))}%")
            self._chk_auto_speak.setChecked(tts.auto_speak)
            self._chk_interrupt.setChecked(tts.interrupt_previous)

            hk = self._config.hotkeys
            self._hk_capture.setKeySequence(QKeySequence(hk.capture_region))
            self._hk_set_default.setKeySequence(QKeySequence(hk.set_default_region))
            self._hk_cap_default.setKeySequence(QKeySequence(hk.capture_default_region))
            self._hk_stop.setKeySequence(QKeySequence(hk.stop_speaking))

            self._chk_min_to_tray.setChecked(self._config.minimize_to_tray)
            self._chk_start_min.setChecked(self._config.start_minimized)
            self._update_default_region_label()

            arc = self._config.capture_archive.normalized()
            self._config.capture_archive = arc
            self._chk_auto_save_captures.setChecked(arc.auto_save)
            self._spin_auto_save_max_count.setValue(arc.max_count)
            self._spin_auto_save_max_mb.setValue(arc.max_mb)
            self._refresh_capture_archive_ui()
            self.refresh_preset_list()
        finally:
            self._updating_ui = False

    def refresh_preset_list(self, select_name: str | None = None) -> list[str]:
        """Reload the named preset dropdown from the system presets directory."""
        prev_selected = (
            select_name
            if select_name is not None
            else self._combo_presets.currentData()
        )
        names = list_named_presets(self._config_dir)
        self._combo_presets.blockSignals(True)
        try:
            self._combo_presets.clear()
            if not names:
                self._combo_presets.addItem("（尚無已保存設定）", "")
                self._combo_presets.setEnabled(False)
                self._btn_load_preset.setEnabled(False)
                self._btn_delete_preset.setEnabled(False)
            else:
                for preset_name in names:
                    self._combo_presets.addItem(preset_name, preset_name)
                self._combo_presets.setEnabled(True)
                self._btn_load_preset.setEnabled(True)
                self._btn_delete_preset.setEnabled(True)
                if prev_selected:
                    idx = self._combo_presets.findData(prev_selected)
                    if idx >= 0:
                        self._combo_presets.setCurrentIndex(idx)
        finally:
            self._combo_presets.blockSignals(False)
        return names

    def save_preset(self, name: str) -> Path:
        """Save current configuration as a named preset inside the system directory."""
        clean = validate_preset_name(name)
        saved = save_named_preset(clean, self._config, config_dir=self._config_dir)
        self.refresh_preset_list(select_name=clean)
        self.statusBar().showMessage(f"已保存設定「{clean}」")
        return saved

    def load_preset(self, name: str) -> None:
        """Load a named preset from the system directory and apply it immediately."""
        clean = validate_preset_name(name)
        loaded = load_named_preset(clean, config_dir=self._config_dir)
        self._config = loaded
        self._load_config_into_ui()
        self.refresh_preset_list(select_name=clean)
        self._apply_hotkeys(show_status=False)
        self._refresh_filtered_preview()
        self._persist_config_now()
        self.statusBar().showMessage(f"已載入設定「{clean}」")

    def delete_preset(self, name: str) -> bool:
        """Delete a named preset from the system directory and refresh the dropdown."""
        clean = validate_preset_name(name)
        removed = delete_named_preset(clean, config_dir=self._config_dir)
        self.refresh_preset_list()
        if removed:
            self.statusBar().showMessage(f"已刪除設定「{clean}」")
        return removed

    def _on_save_preset_clicked(self) -> None:
        raw_name = self._edit_preset_name.text()
        try:
            clean = validate_preset_name(raw_name)
        except ValueError as exc:
            QMessageBox.warning(self, "設定名稱無效", str(exc))
            self._edit_preset_name.setFocus()
            return

        existing = list_named_presets(self._config_dir)
        if any(item.casefold() == clean.casefold() for item in existing):
            reply = QMessageBox.question(
                self,
                "覆蓋已保存設定",
                f"設定「{clean}」已存在，確定要覆蓋嗎？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        try:
            self.save_preset(clean)
        except Exception as exc:
            QMessageBox.warning(self, "保存設定失敗", str(exc))
            return
        self._edit_preset_name.setText(clean)

    def _on_load_preset_clicked(self) -> None:
        name = str(self._combo_presets.currentData() or "").strip()
        if not name:
            return
        try:
            self.load_preset(name)
        except Exception as exc:
            QMessageBox.warning(self, "載入設定失敗", str(exc))

    def _on_delete_preset_clicked(self) -> None:
        name = str(self._combo_presets.currentData() or "").strip()
        if not name:
            return
        reply = QMessageBox.question(
            self,
            "刪除已保存設定",
            f"確定要刪除設定「{name}」嗎？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            self.delete_preset(name)
        except Exception as exc:
            QMessageBox.warning(self, "刪除設定失敗", str(exc))

    def export_config_to_path(self, dest_path: Path) -> Path:
        """Export the current configuration to a user-specified JSON path."""
        return save_config(self._config, dest_path)

    def import_config_from_path(self, src_path: Path) -> None:
        """Import a configuration JSON file, update UI/hotkeys, and persist."""
        imported = load_config_strict(src_path)
        self._config = imported
        self._load_config_into_ui()
        self._apply_hotkeys(show_status=False)
        self._refresh_filtered_preview()
        self._persist_config_now()

    def export_config_dialog(self) -> None:
        with self._hotkey_manager.suspend_temporarily():
            path, _ = QFileDialog.getSaveFileName(
                self,
                "匯出目前設定檔",
                "win-ocr-tts-config.json",
                "JSON 設定檔 (*.json)",
            )
        if not path:
            return
        try:
            saved = self.export_config_to_path(Path(path))
        except Exception as exc:
            QMessageBox.warning(self, "匯出失敗", str(exc))
            return
        self.statusBar().showMessage(f"已匯出設定檔至：{saved}")

    def import_config_dialog(self) -> None:
        with self._hotkey_manager.suspend_temporarily():
            path, _ = QFileDialog.getOpenFileName(
                self,
                "匯入設定檔",
                "",
                "JSON 設定檔 (*.json)",
            )
        if not path:
            return
        try:
            self.import_config_from_path(Path(path))
        except Exception as exc:
            QMessageBox.warning(self, "匯入失敗", str(exc))
            return
        self.statusBar().showMessage(f"已成功匯入設定檔：{path}")

    def _schedule_save_config(self) -> None:
        self._save_timer.start()

    def _persist_config_now(self) -> None:
        try:
            save_config(self._config, self._config_path)
        except OSError as exc:
            self.statusBar().showMessage(f"儲存設定失敗: {exc}")

    def _connect_external_signals(self) -> None:
        self._hotkey_manager.triggered.connect(self._on_global_hotkey)
        self._tray.show_window_requested.connect(self.restore_from_tray)
        self._tray.capture_region_requested.connect(
            lambda: self.start_interactive_capture(hide_main_window=False)
        )
        self._tray.set_default_region_requested.connect(
            lambda: self.start_set_default_region(hide_main_window=False)
        )
        self._tray.capture_default_region_requested.connect(
            self.capture_default_and_read
        )
        self._tray.stop_speaking_requested.connect(self.stop_speaking)
        self._tray.pause_hotkeys_requested.connect(self.pause_hotkeys)
        self._tray.resume_hotkeys_requested.connect(self.resume_hotkeys)
        self._tray.quit_requested.connect(self.quit_application)

    # ------------------------------------------------------------------
    # Preview Layout Switching (Browser-Style Tabs + Ctrl+Tab Toggle)
    # ------------------------------------------------------------------

    def _find_preview_tab(self, layout_mode: str) -> int:
        for i in range(self._preview_tab_bar.count()):
            if self._preview_tab_bar.tabData(i) == layout_mode:
                return i
        return -1

    def _set_preview_layout_tab(self, layout_mode: str, apply: bool = False) -> None:
        tab_idx = self._find_preview_tab(layout_mode)
        if tab_idx < 0:
            tab_idx = 0
        self._preview_tab_bar.setCurrentIndex(tab_idx)
        if apply:
            actual_mode = str(self._preview_tab_bar.tabData(tab_idx) or "vertical")
            self._apply_preview_layout(actual_mode)

    def _on_preview_layout_changed(self, tab_index: int) -> None:
        if self._updating_ui or tab_index < 0:
            return
        layout_mode = str(self._preview_tab_bar.tabData(tab_index) or "vertical")
        self._config.preview_layout = layout_mode
        self._apply_preview_layout(layout_mode)
        self._schedule_save_config()

    def _toggle_single_preview_tab(self) -> None:
        """Toggle between raw_only and processed_only on Ctrl+Tab."""
        current_mode = self._config.preview_layout
        if current_mode == "raw_only":
            self._set_preview_layout_tab("processed_only")
            self.statusBar().showMessage("已切換檢視：僅顯示處理後截圖（Ctrl+Tab 切換）")
        elif current_mode == "processed_only":
            self._set_preview_layout_tab("raw_only")
            self.statusBar().showMessage("已切換檢視：僅顯示原始截圖（Ctrl+Tab 切換）")

    def _apply_preview_layout(self, layout_mode: str) -> None:
        if layout_mode == "horizontal":
            self._preview_splitter.setOrientation(Qt.Orientation.Horizontal)
            self._raw_container.show()
            self._proc_container.show()
        elif layout_mode == "raw_only":
            self._raw_container.show()
            self._proc_container.hide()
        elif layout_mode == "processed_only":
            self._raw_container.hide()
            self._proc_container.show()
            if self._btn_eyedropper.isChecked():
                self._btn_eyedropper.setChecked(False)
        else:  # vertical
            self._preview_splitter.setOrientation(Qt.Orientation.Vertical)
            self._raw_container.show()
            self._proc_container.show()

        # Re-scale previews cleanly after layout geometry changes
        QTimer.singleShot(0, self._preview_raw._update_scaled_pixmap)
        QTimer.singleShot(0, self._preview_processed._update_scaled_pixmap)

    # ------------------------------------------------------------------
    # Capabilities (OCR Languages & TTS Voices)
    # ------------------------------------------------------------------

    def refresh_capabilities(self) -> None:
        self._worker.query_capabilities(
            on_done=lambda langs, voices: self._bridge.capabilities_loaded.emit(
                langs, voices
            ),
            on_error=lambda err: self._bridge.worker_error.emit(err),
        )

    def _on_capabilities_loaded(
        self, languages: list[OcrLanguageInfo], voices: list[VoiceInfo]
    ) -> None:
        self._winrt_voices = list(voices)
        self._updating_ui = True
        try:
            saved_lang = self._config.ocr_language
            self._combo_ocr_lang.clear()
            self._combo_ocr_lang.addItem("自動（Windows 系統設定語言）", "")
            for lang in languages:
                self._combo_ocr_lang.addItem(f"{lang.display_name} ({lang.tag})", lang.tag)
            lang_idx = self._combo_ocr_lang.findData(saved_lang)
            self._combo_ocr_lang.setCurrentIndex(lang_idx if lang_idx >= 0 else 0)

            if self._config.tts.engine == "winrt":
                self._repopulate_voice_combo()
        finally:
            self._updating_ui = False

        mode_label = (
            "Edge 線上神經語音"
            if self._config.tts.engine == "edge"
            else "Windows 本機離線語音"
        )
        self.statusBar().showMessage(
            f"已偵測 {len(languages)} 種 OCR 語言、{len(voices)} 種本機語音（目前引擎：{mode_label}）"
        )

    # ------------------------------------------------------------------
    # Unified Custom Color Filter (RGB/HSV), Pills, Hover Preview & Multi-Open Editors
    # ------------------------------------------------------------------

    def _find_rule_index(self, rule_id: str) -> int:
        for i, rule in enumerate(self._config.image_filter.color_rules):
            if rule.id == rule_id:
                return i
        return -1

    def _find_rule_by_id(self, rule_id: str) -> ColorFilterRule | None:
        idx = self._find_rule_index(rule_id)
        if idx < 0:
            return None
        return self._config.image_filter.color_rules[idx]

    def _submit_async_filter(self, *, run_ocr: bool) -> None:
        """Apply filter off the GUI thread (using cached arrays) and optionally run silent OCR."""
        if self._raw_image is None:
            self._processed_image = None
            self._preview_processed.set_pil_image(None)
            return
        raw_ref = self._raw_image
        if run_ocr:
            self.statusBar().showMessage("正在套用濾鏡並執行 Windows 原生 OCR 辨識...")
        self._worker.submit_filter_and_ocr(
            raw_image=raw_ref,
            filter_settings=self._config.image_filter,
            ocr_language=self._config.ocr_language,
            clean_cjk_spaces=self._config.clean_cjk_spaces,
            run_ocr=run_ocr,
            on_preview_done=lambda proc, ref=raw_ref: self._bridge.preview_ready.emit(
                ref, proc
            ),
            on_ocr_done=lambda res: self._bridge.ocr_finished.emit(res),
            on_error=lambda err: self._bridge.worker_error.emit(err),
        )

    def _on_async_preview_ready(self, raw_ref: object, processed: object) -> None:
        if raw_ref is not self._raw_image or not isinstance(processed, Image.Image):
            return
        self._processed_image = processed
        self._preview_processed.set_pil_image(processed)

    def _schedule_filter_update(self, *, immediate_preview: bool = False) -> None:
        """Schedule off-thread preview update and debounced silent OCR."""
        if immediate_preview:
            self._preview_debounce_timer.stop()
            self._submit_async_filter(run_ocr=False)
        else:
            self._preview_debounce_timer.start()
        self._ocr_debounce_timer.start()
        self._schedule_save_config()

    def _run_debounced_silent_ocr(self) -> None:
        """Run off-thread filter + silent OCR without triggering TTS."""
        if self._raw_image is None:
            return
        self._preview_debounce_timer.stop()
        self._submit_async_filter(run_ocr=True)

    def _on_drag_throttle_tick(self) -> None:
        """Periodically update AFTER preview + silent OCR while the user is scrubbing."""
        if not self._drag_dirty:
            self._drag_throttle_timer.stop()
            return
        self._drag_dirty = False
        self._submit_async_filter(run_ocr=True)

    def _update_color_count_label(self) -> None:
        rules = self._config.image_filter.color_rules
        enabled_count = sum(1 for r in rules if r.enabled)
        if enabled_count > 0:
            self._disabled_all_snapshot = None
        self._lbl_color_count.setText(
            f"已保留顏色（啟用 {enabled_count} / 共 {len(rules)} 色）："
        )

        if not rules:
            self._btn_toggle_all_colors.setText("停用")
            self._btn_toggle_all_colors.setEnabled(False)
            self._btn_toggle_all_colors.setToolTip("尚未新增任何顏色規則")
            self._btn_toggle_all_colors.setStyleSheet(
                "QPushButton { background-color: #1e293b; border: 1px solid #334155; "
                "color: #64748b; padding: 6px 10px; }"
            )
        elif enabled_count > 0:
            self._btn_toggle_all_colors.setText("停用")
            self._btn_toggle_all_colors.setEnabled(True)
            self._btn_toggle_all_colors.setToolTip(
                "暫時停用所有顏色規則（直接以原圖辨識，再次點擊可還原）"
            )
            self._btn_toggle_all_colors.setStyleSheet(
                "QPushButton { background-color: #422006; border: 1px solid #eab308; "
                "color: #fef08a; padding: 6px 10px; font-weight: 600; }"
                "QPushButton:hover { background-color: #713f12; border-color: #facc15; }"
            )
        elif self._disabled_all_snapshot is not None:
            self._btn_toggle_all_colors.setText("還原")
            self._btn_toggle_all_colors.setEnabled(True)
            self._btn_toggle_all_colors.setToolTip("還原按「停用」前各顏色的啟用狀態")
            self._btn_toggle_all_colors.setStyleSheet(
                "QPushButton { background-color: #14532d; border: 1px solid #22c55e; "
                "color: #dcfce7; padding: 6px 10px; font-weight: 600; }"
                "QPushButton:hover { background-color: #166534; border-color: #4ade80; }"
            )
        else:
            self._btn_toggle_all_colors.setText("全啟用")
            self._btn_toggle_all_colors.setEnabled(True)
            self._btn_toggle_all_colors.setToolTip("啟用所有顏色規則")
            self._btn_toggle_all_colors.setStyleSheet(
                "QPushButton { background-color: #14532d; border: 1px solid #22c55e; "
                "color: #dcfce7; padding: 6px 10px; font-weight: 600; }"
                "QPushButton:hover { background-color: #166534; border-color: #4ade80; }"
            )

    def toggle_disable_or_restore_all(self) -> bool:
        """Single-button toggle: disable all -> restore snapshot (or enable all if no snapshot)."""
        rules = self._config.image_filter.color_rules
        if not rules:
            return False
        if any(r.enabled for r in rules):
            return self.disable_all_color_rules()
        if self._disabled_all_snapshot is not None:
            return self.restore_disabled_color_rules()
        for rule in rules:
            rule.enabled = True
        for rule in rules:
            self._refresh_single_pill(rule.id)
            editor = self._open_editors.get(rule.id)
            if editor is not None:
                editor.sync_from_rule(rule)
        self._update_color_count_label()
        self._schedule_filter_update(immediate_preview=True)
        self.statusBar().showMessage("已啟用全部顏色規則")
        return True

    def disable_all_color_rules(self) -> bool:
        """Disable every color rule, remembering previously enabled IDs for restore."""
        rules = self._config.image_filter.color_rules
        currently_enabled = {r.id for r in rules if r.enabled}
        if not currently_enabled:
            return False
        self._disabled_all_snapshot = currently_enabled
        for rule in rules:
            rule.enabled = False
        for rule in rules:
            self._refresh_single_pill(rule.id)
            editor = self._open_editors.get(rule.id)
            if editor is not None:
                editor.sync_from_rule(rule)
        self._update_color_count_label()
        self._schedule_filter_update(immediate_preview=True)
        self.statusBar().showMessage(
            "已停用全部顏色（目前直接以原圖辨識，可按「還原」恢復）"
        )
        return True

    def restore_disabled_color_rules(self) -> bool:
        """Restore the exact enabled/disabled states captured before disable_all."""
        if self._disabled_all_snapshot is None:
            return False
        saved = self._disabled_all_snapshot
        self._disabled_all_snapshot = None
        for rule in self._config.image_filter.color_rules:
            rule.enabled = rule.id in saved
        for rule in self._config.image_filter.color_rules:
            self._refresh_single_pill(rule.id)
            editor = self._open_editors.get(rule.id)
            if editor is not None:
                editor.sync_from_rule(rule)
        self._update_color_count_label()
        self._schedule_filter_update(immediate_preview=True)
        self.statusBar().showMessage("已還原先前啟用的顏色規則")
        return True

    def _rebuild_color_chips(self) -> None:
        """Render all custom color rules as fixed-size wrapping pills."""
        self._hide_hover_preview()
        self._pill_widgets.clear()
        while self._color_flow.count():
            item = self._color_flow.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

        rules = self._config.image_filter.color_rules
        self._update_color_count_label()

        if not rules:
            empty_lbl = QLabel(
                "尚未設定保留顏色，請點擊「點原圖吸色（放大鏡）」或「＋ 新增顏色...」"
            )
            empty_lbl.setObjectName("hintLabel")
            empty_lbl.setStyleSheet(
                "background: transparent; border: none; color: #94a3b8; padding: 4px;"
            )
            self._color_flow.addWidget(empty_lbl)
            return

        for rule in rules:
            pill = ColorPillWidget(
                rule,
                is_editing=rule.id in self._open_editors,
                is_replacing=self._eyedropper_replace_rule_id == rule.id,
            )
            pill.edit_requested.connect(self.open_color_editor)
            pill.toggle_enabled_requested.connect(self.toggle_color_rule_enabled)
            pill.context_menu_requested.connect(self._show_color_chip_menu)
            pill.hover_entered.connect(self._on_pill_hover_entered)
            pill.hover_left.connect(self._on_pill_hover_left)
            self._color_flow.addWidget(pill)
            self._pill_widgets[rule.id] = pill

    def _refresh_single_pill(self, rule_id: str) -> None:
        rule = self._find_rule_by_id(rule_id)
        pill = self._pill_widgets.get(rule_id)
        if rule is None or pill is None:
            return
        pill.update_from_rule(
            rule,
            is_editing=rule_id in self._open_editors,
            is_replacing=self._eyedropper_replace_rule_id == rule_id,
        )
        self._update_color_count_label()
        self._hover_popup.refresh_rule(rule)

    def _on_pill_hover_entered(self, rule_id: str, anchor_widget: object) -> None:
        if not isinstance(anchor_widget, QWidget):
            return
        self._pending_hover_rule_id = rule_id
        self._pending_hover_anchor = anchor_widget
        self._hover_timer.start()

    def _on_pill_hover_left(self, rule_id: str) -> None:
        if self._pending_hover_rule_id == rule_id:
            self._hover_timer.stop()
            self._pending_hover_rule_id = None
            self._pending_hover_anchor = None
        if self._hover_popup.current_rule_id == rule_id:
            self._hover_popup.hide()

    def _show_pending_hover_preview(self) -> None:
        rule_id = self._pending_hover_rule_id
        anchor = self._pending_hover_anchor
        if not rule_id or anchor is None:
            return
        rule = self._find_rule_by_id(rule_id)
        if rule is None or not anchor.isVisible():
            return
        self._hover_popup.show_for_rule(rule, anchor)

    def _hide_hover_preview(self) -> None:
        self._hover_timer.stop()
        self._pending_hover_rule_id = None
        self._pending_hover_anchor = None
        self._hover_popup.hide()

    def _build_color_chip_menu(self, rule_id: str) -> QMenu:
        """Create the right-click context menu for a color pill."""
        rule = self._find_rule_by_id(rule_id)
        menu = QMenu(self)

        act_edit = menu.addAction("編輯 (Edit)...")
        act_edit.triggered.connect(lambda: self.open_color_editor(rule_id))

        toggle_label = (
            "停用 (Disable)" if (rule is not None and rule.enabled) else "啟用 (Enable)"
        )
        act_toggle = menu.addAction(toggle_label)
        act_toggle.triggered.connect(lambda: self.toggle_color_rule_enabled(rule_id))

        act_dup = menu.addAction("複製 (Duplicate)")
        act_dup.triggered.connect(lambda: self.duplicate_color_rule(rule_id))

        act_eyedrop = menu.addAction("使用吸色工具取代（放大鏡）")
        act_eyedrop.triggered.connect(
            lambda: self._start_eyedropper_replace_rule(rule_id)
        )

        menu.addSeparator()
        act_remove = menu.addAction("移除 (Remove)")
        act_remove.triggered.connect(lambda: self.remove_color_rule(rule_id))
        return menu

    def _show_color_chip_menu(self, rule_id: str, global_pos: QPoint) -> None:
        if self._find_rule_by_id(rule_id) is None:
            return
        self._hide_hover_preview()
        menu = self._build_color_chip_menu(rule_id)
        menu.exec(global_pos)

    def open_color_editor(self, rule_id: str) -> ColorRuleEditorWindow | None:
        """Open (or raise existing) modeless editor window for the specified color rule."""
        rule = self._find_rule_by_id(rule_id)
        if rule is None:
            return None
        self._hide_hover_preview()

        existing = self._open_editors.get(rule_id)
        if existing is not None:
            existing.sync_from_rule(rule)
            existing.show()
            existing.raise_()
            existing.activateWindow()
            return existing

        editor = ColorRuleEditorWindow(
            rule,
            parent=self,
            hotkey_suspender=self._hotkey_manager.suspend_temporarily,
        )
        editor.rule_changed.connect(self._on_editor_rule_changed)
        editor.rule_scrub_finished.connect(self._on_editor_scrub_finished)
        editor.eyedropper_requested.connect(self._start_eyedropper_replace_rule)
        editor.window_closed.connect(self._on_editor_window_closed)

        # Cascade multiple open editors neatly so they don't stack directly on top of each other
        offset = (len(self._open_editors) % 6) * 28
        base_pos = self.frameGeometry().topLeft() + QPoint(80 + offset, 80 + offset)
        editor.move(base_pos)

        self._open_editors[rule_id] = editor
        self._refresh_single_pill(rule_id)
        editor.show()
        editor.raise_()
        editor.activateWindow()
        return editor

    def _on_editor_rule_changed(self, rule_id: str, is_scrubbing: bool) -> None:
        self._refresh_single_pill(rule_id)
        if is_scrubbing:
            self._drag_dirty = True
            self._preview_debounce_timer.stop()
            self._ocr_debounce_timer.stop()
            if not self._drag_throttle_timer.isActive():
                self._drag_throttle_timer.start()
            return
        self._drag_throttle_timer.stop()
        self._drag_dirty = False
        self._schedule_filter_update(immediate_preview=False)

    def _on_editor_scrub_finished(self, rule_id: str) -> None:
        """Immediately refresh AFTER preview + silent OCR when mouse is released."""
        self._drag_throttle_timer.stop()
        self._drag_dirty = False
        self._preview_debounce_timer.stop()
        self._ocr_debounce_timer.stop()
        self._refresh_single_pill(rule_id)
        self._submit_async_filter(run_ocr=True)
        self._schedule_save_config()

    def _on_editor_window_closed(self, rule_id: str) -> None:
        self._open_editors.pop(rule_id, None)
        self._refresh_single_pill(rule_id)

    def _close_color_editor(self, rule_id: str) -> None:
        editor = self._open_editors.pop(rule_id, None)
        if editor is not None:
            try:
                editor.window_closed.disconnect(self._on_editor_window_closed)
            except (RuntimeError, TypeError):
                pass
            editor.close()

    def _close_all_color_editors(self) -> None:
        for rule_id in list(self._open_editors.keys()):
            self._close_color_editor(rule_id)

    def _start_eyedropper_replace_rule(self, rule_id: str) -> None:
        """Enter magnifier eyedropper mode to replace the color of `rule_id`."""
        if self._find_rule_by_id(rule_id) is None:
            return
        self._hide_hover_preview()
        prev_id = self._eyedropper_replace_rule_id
        self._eyedropper_replace_rule_id = rule_id
        if prev_id and prev_id != rule_id:
            self._refresh_single_pill(prev_id)
        if self._btn_eyedropper.isChecked():
            self._on_eyedropper_toggled(True)
        else:
            self._btn_eyedropper.setChecked(True)
        self._refresh_single_pill(rule_id)
        self.raise_()
        self.activateWindow()

    def add_target_color(
        self, r: int, g: int, b: int, *, mode: str = "rgb"
    ) -> ColorFilterRule:
        """Append a new custom ColorFilterRule (no count limit)."""
        rule = ColorFilterRule.from_rgb((int(r), int(g), int(b)), mode=mode)
        self._config.image_filter.color_rules.append(rule)
        self._rebuild_color_chips()
        self._schedule_filter_update(immediate_preview=True)
        return rule

    def replace_color_rule_rgb(self, rule_id: str, r: int, g: int, b: int) -> bool:
        """Replace RGB color of `rule_id` and sync its pill and open editor."""
        rule = self._find_rule_by_id(rule_id)
        if rule is None:
            return False
        rule.rgb = (int(r), int(g), int(b))
        rule.reset_hsv_defaults()
        self._refresh_single_pill(rule_id)
        editor = self._open_editors.get(rule_id)
        if editor is not None:
            editor.sync_from_rule(rule)
        self._schedule_filter_update(immediate_preview=True)
        return True

    def toggle_color_rule_enabled(self, rule_id: str) -> bool | None:
        """Toggle enabled/disabled state for `rule_id`. Returns new enabled state."""
        rule = self._find_rule_by_id(rule_id)
        if rule is None:
            return None
        rule.enabled = not rule.enabled
        self._refresh_single_pill(rule_id)
        editor = self._open_editors.get(rule_id)
        if editor is not None:
            editor.sync_from_rule(rule)
        self._schedule_filter_update(immediate_preview=True)
        state_str = "已啟用" if rule.enabled else "已停用"
        self.statusBar().showMessage(f"{state_str}顏色 {rule.hex_code}")
        return rule.enabled

    def duplicate_color_rule(self, rule_id: str) -> ColorFilterRule | None:
        """Duplicate `rule_id` directly after the original rule with a new unique id."""
        idx = self._find_rule_index(rule_id)
        if idx < 0:
            return None
        rules = self._config.image_filter.color_rules
        cloned = rules[idx].duplicate()
        rules.insert(idx + 1, cloned)
        self._rebuild_color_chips()
        self._schedule_filter_update(immediate_preview=True)
        self.statusBar().showMessage(f"已複製顏色規則 {cloned.hex_code}")
        return cloned

    def remove_color_rule(self, rule_id: str) -> bool:
        """Remove `rule_id`, closing any open editor for it."""
        idx = self._find_rule_index(rule_id)
        if idx < 0:
            return False
        removed = self._config.image_filter.color_rules.pop(idx)
        self._close_color_editor(rule_id)
        if self._eyedropper_replace_rule_id == rule_id:
            self._eyedropper_replace_rule_id = None
            if self._btn_eyedropper.isChecked():
                self._btn_eyedropper.setChecked(False)
        self._rebuild_color_chips()
        self._schedule_filter_update(immediate_preview=True)
        self.statusBar().showMessage(f"已移除顏色 {removed.hex_code}")
        return True

    def _add_color_via_dialog(self) -> None:
        with self._hotkey_manager.suspend_temporarily():
            chosen = QColorDialog.getColor(
                QColor(255, 255, 255), self, "新增目標文字顏色"
            )
        if chosen.isValid():
            rule = self.add_target_color(chosen.red(), chosen.green(), chosen.blue())
            self.statusBar().showMessage(
                f"已新增顏色 {rule.hex_code}（共 {len(self._config.image_filter.color_rules)} 色）"
            )

    def _clear_target_colors(self) -> None:
        self._close_all_color_editors()
        self._config.image_filter.color_rules.clear()
        self._disabled_all_snapshot = None
        self._eyedropper_replace_rule_id = None
        if self._btn_eyedropper.isChecked():
            self._btn_eyedropper.setChecked(False)
        self._rebuild_color_chips()
        self._schedule_filter_update(immediate_preview=True)
        self.statusBar().showMessage("已清空自訂保留顏色")

    def _on_eyedropper_toggled(self, checked: bool) -> None:
        if checked:
            self._hide_hover_preview()
            if self._config.preview_layout == "processed_only":
                # Ensure original screenshot is visible so the user can pick from it
                self._set_preview_layout_tab("raw_only")
        self._preview_raw.set_eyedropper_enabled(checked)
        if checked:
            if self._eyedropper_replace_rule_id is not None:
                rule = self._find_rule_by_id(self._eyedropper_replace_rule_id)
                label = rule.hex_code if rule is not None else self._eyedropper_replace_rule_id
                self._lbl_raw_title.setText(
                    f"原始截圖（正在取代 {label}：對準字線左鍵點擊，右鍵或 Esc 取消）"
                )
                self.statusBar().showMessage(
                    f"吸色取代模式：請點擊原始截圖上的像素以取代 {label}"
                )
            else:
                self._lbl_raw_title.setText(
                    "原始截圖（移動滑鼠放大鏡對準字線，左鍵連續吸色，右鍵或 Esc 結束）"
                )
                self.statusBar().showMessage(
                    "吸色放大鏡已開啟：移至原始截圖左鍵可連續新增顏色（無數量上限），右鍵或 Esc 退出"
                )
        else:
            prev_id = self._eyedropper_replace_rule_id
            self._eyedropper_replace_rule_id = None
            if prev_id is not None:
                self._refresh_single_pill(prev_id)
            self._lbl_raw_title.setText("原始截圖")

    def _on_color_picked_from_preview(self, r: int, g: int, b: int) -> None:
        if self._eyedropper_replace_rule_id is not None:
            rule_id = self._eyedropper_replace_rule_id
            self._eyedropper_replace_rule_id = None
            replaced = self.replace_color_rule_rgb(rule_id, r, g, b)
            self._btn_eyedropper.setChecked(False)
            if replaced:
                self.statusBar().showMessage(
                    f"已使用吸色工具將顏色更新為 {format_rgb_hex(r, g, b)}"
                )
            return

        rule = self.add_target_color(r, g, b)
        count = len(self._config.image_filter.color_rules)
        self.statusBar().showMessage(
            f"已吸取並加入 {rule.hex_code}（目前共 {count} 色）"
        )

    def _refresh_filtered_preview(self) -> None:
        if self._raw_image is None:
            self._processed_image = None
            self._preview_processed.set_pil_image(None)
            return
        self._processed_image = process_image(
            self._raw_image, self._config.image_filter
        )
        self._preview_processed.set_pil_image(self._processed_image)

    def _load_test_image(self) -> None:
        with self._hotkey_manager.suspend_temporarily():
            path, _ = QFileDialog.getOpenFileName(
                self,
                "選擇測試圖片",
                "",
                "圖片檔案 (*.png *.jpg *.jpeg *.bmp *.webp *.tif *.tiff)",
            )
        if not path:
            return
        try:
            img = Image.open(path).convert("RGB")
        except Exception as exc:
            QMessageBox.warning(self, "無法開啟圖片", str(exc))
            return
        self._set_captured_image(img, run_ocr=True, speak_after=False)

    def _rerun_ocr_on_current_image(self) -> None:
        if self._raw_image is None:
            self.statusBar().showMessage("目前沒有截圖可供辨識")
            return
        self._refresh_filtered_preview()
        assert self._processed_image is not None
        self._submit_ocr_pipeline(self._processed_image, speak_after=True)

    # ------------------------------------------------------------------
    # Screen Capture & Overlay Workflows
    # ------------------------------------------------------------------

    def _on_global_hotkey(self, action: str) -> None:
        if action == "capture_region":
            self.start_interactive_capture(hide_main_window=False)
        elif action == "set_default_region":
            self.start_set_default_region(hide_main_window=False)
        elif action == "capture_default_region":
            self.capture_default_and_read()
        elif action == "stop_speaking":
            self.stop_speaking()

    def start_interactive_capture(self, hide_main_window: bool = False) -> None:
        """Mode 1: Let user draw a rectangle, then filter -> OCR -> TTS."""
        self._launch_overlay(
            banner_text="拖曳滑鼠框選截圖區域並朗讀（按 Esc 或右鍵取消）",
            hide_main_window=hide_main_window,
            on_selected=self._on_interactive_capture_selected,
        )

    def start_set_default_region(self, hide_main_window: bool = False) -> None:
        """Mode 2: Let user draw and save the default capture region."""
        self._launch_overlay(
            banner_text="拖曳滑鼠設定【預設截圖區域】（按 Esc 或右鍵取消）",
            hide_main_window=hide_main_window,
            on_selected=self._on_default_region_selected,
        )

    def _restore_after_overlay_if_needed(self) -> None:
        if not self._restore_after_overlay:
            return
        self._restore_after_overlay = False
        self.setWindowOpacity(1.0)
        self.show()
        hwnd = int(self.winId())
        QTimer.singleShot(0, lambda: set_window_transitions_disabled(hwnd, False))

    def _launch_overlay(
        self,
        banner_text: str,
        hide_main_window: bool,
        on_selected,
    ) -> None:
        if self._active_overlay is not None or self._overlay_pending:
            return
        if self._btn_eyedropper.isChecked():
            self._btn_eyedropper.setChecked(False)

        self._hide_hover_preview()
        QToolTip.hideText()
        self._restore_after_overlay = False
        if hide_main_window and self.isVisible():
            self._overlay_pending = True
            self._restore_after_overlay = True
            set_window_transitions_disabled(int(self.winId()), True)
            self.setWindowOpacity(0.0)
            self.hide()
            QApplication.processEvents()
            QTimer.singleShot(
                200, lambda: self._open_overlay_now(banner_text, on_selected)
            )
        else:
            self._open_overlay_now(banner_text, on_selected)

    def _open_overlay_now(self, banner_text: str, on_selected) -> None:
        self._overlay_pending = False
        if self._restore_after_overlay:
            QApplication.processEvents()
            flush_dwm(2)
        try:
            frozen_img, virtual_region = capture_virtual_screen()
        except Exception as exc:
            self._restore_after_overlay_if_needed()
            self._on_worker_error(f"螢幕擷取失敗: {exc}")
            return

        overlay = RegionSelectorOverlay(
            frozen_image=frozen_img,
            virtual_region=virtual_region,
            banner_text=banner_text,
        )
        self._active_overlay = overlay

        def _handle_selected(region: CaptureRegion, cropped: Image.Image) -> None:
            self._active_overlay = None
            self._restore_after_overlay_if_needed()
            on_selected(region, cropped)

        def _handle_canceled() -> None:
            self._active_overlay = None
            self._restore_after_overlay_if_needed()
            self.statusBar().showMessage("已取消框選")

        overlay.region_selected.connect(_handle_selected)
        overlay.canceled.connect(_handle_canceled)
        overlay.show()
        overlay.raise_()
        overlay.activateWindow()

    def _on_interactive_capture_selected(
        self, _region: CaptureRegion, cropped: Image.Image
    ) -> None:
        self._set_captured_image(
            cropped, run_ocr=True, speak_after=True, allow_auto_save=True
        )

    def _on_default_region_selected(
        self, region: CaptureRegion, cropped: Image.Image
    ) -> None:
        self._config.default_region = region
        self._update_default_region_label()
        self._persist_config_now()
        self._set_captured_image(cropped, run_ocr=False, speak_after=False)
        msg = f"已設定預設截圖區域：{region.format_label()}"
        self.statusBar().showMessage(msg)
        self._tray.notify("預設截圖區域已更新", msg)

    def capture_default_and_read(self) -> None:
        """Mode 3: Capture the saved default region immediately, then filter -> OCR -> TTS."""
        region = self._config.default_region
        if region is None or not region.is_valid():
            hk = self._config.hotkeys.set_default_region or "設定預設區域按鈕"
            msg = f"尚未設定預設截圖區域，請先按 {hk} 框選預設區域。"
            self.statusBar().showMessage(msg)
            self._tray.notify("尚未設定預設區域", msg)
            return

        try:
            img = capture_region(region)
        except Exception as exc:
            self._on_worker_error(f"預設區域截圖失敗: {exc}")
            return

        self._set_captured_image(
            img, run_ocr=True, speak_after=True, allow_auto_save=True
        )

    def _load_default_test_image(self) -> None:
        """Load the built-in color-space calibration chart on startup for filter tuning."""
        try:
            asset = resources.files("win_ocr_tts").joinpath(
                "assets", "color_filter_test.webp"
            )
            with resources.as_file(asset) as img_path:
                if not img_path.is_file():
                    return
                with Image.open(img_path) as img:
                    loaded = img.convert("RGB")
        except Exception:
            return
        self._set_captured_image(loaded, run_ocr=False, speak_after=False)

    def _set_captured_image(
        self,
        image: Image.Image,
        run_ocr: bool,
        speak_after: bool,
        *,
        allow_auto_save: bool = False,
    ) -> None:
        self._raw_image = image
        self._processed_image = process_image(image, self._config.image_filter)
        if run_ocr and self._processed_image is not None:
            if allow_auto_save and self._config.capture_archive.auto_save:
                self._pending_auto_save_ctx = (
                    self._raw_image,
                    self._processed_image,
                    self._config.image_filter.normalized(),
                )
            else:
                self._pending_auto_save_ctx = None
            # Launch OCR + TTS immediately before QPixmap conversion/scaling on GUI thread
            self._submit_ocr_pipeline(self._processed_image, speak_after=speak_after)
            raw_ref = self._raw_image
            proc_ref = self._processed_image
            QTimer.singleShot(
                0, lambda: self._render_captured_previews(raw_ref, proc_ref)
            )
        else:
            self._pending_auto_save_ctx = None
            self._render_captured_previews(self._raw_image, self._processed_image)

    def _render_captured_previews(
        self, raw_img: Image.Image | None, proc_img: Image.Image | None
    ) -> None:
        if raw_img is self._raw_image:
            self._preview_raw.set_pil_image(raw_img)
        if proc_img is self._processed_image:
            self._preview_processed.set_pil_image(proc_img)

    def _submit_ocr_pipeline(self, image: Image.Image, speak_after: bool) -> None:
        self.statusBar().showMessage("正在執行 Windows 原生 OCR 辨識...")
        self._worker.submit_ocr(
            image=image,
            ocr_language=self._config.ocr_language,
            clean_cjk_spaces=self._config.clean_cjk_spaces,
            tts_settings=self._config.tts.normalized(),
            speak_after=speak_after,
            on_ocr_done=lambda res: self._bridge.ocr_finished.emit(res),
            on_tts_started=lambda txt: self._bridge.tts_started.emit(txt),
            on_tts_finished=lambda: self._bridge.tts_finished.emit(),
            on_error=lambda err: self._bridge.worker_error.emit(err),
            on_tts_status=lambda msg: self._bridge.tts_status.emit(msg),
        )

    def _update_default_region_label(self) -> None:
        region = self._config.default_region
        if region is not None and region.is_valid():
            self._lbl_default_region.setText(f"預設區域：{region.format_label()}")
        else:
            self._lbl_default_region.setText("預設區域：尚未設定")

    def _clear_default_region(self) -> None:
        self._config.default_region = None
        self._update_default_region_label()
        self._persist_config_now()
        self.statusBar().showMessage("已清除預設截圖區域")

    # ------------------------------------------------------------------
    # OCR & TTS Controls
    # ------------------------------------------------------------------

    def _update_ready_status(self) -> None:
        if self._config.tts.engine == "edge":
            self.statusBar().showMessage("就緒（Edge TTS 線上低延遲串流模式）")
        else:
            self.statusBar().showMessage("就緒（Windows 本機離線模式）")

    def _set_playback_controls(self, speaking: bool, paused: bool) -> None:
        self._is_speaking = speaking
        self._is_paused = speaking and paused
        label = "繼續" if self._is_paused else "暫停"
        self._btn_pause_tts.setEnabled(speaking)
        self._btn_pause_tts.setText(label)
        self._btn_test_pause.setEnabled(speaking)
        self._btn_test_pause.setText(label)

    def _repopulate_voice_combo(self) -> None:
        """Populate voice dropdown and toggle action button based on active TTS engine."""
        prev_updating = self._updating_ui
        self._updating_ui = True
        try:
            self._combo_voice.clear()
            if self._config.tts.engine == "edge":
                self._btn_browse_edge_voices.setVisible(True)
                self._btn_refresh_voices.setVisible(False)
                self._lbl_tts_engine_hint.setText(
                    "需連接網路；常駐預連線＋逐包即時邊收邊播以大幅縮短首字等待，點「＋ 新增語音...」可瀏覽 300+ 微軟神經語音。"
                )
                for entry in self._edge_voices:
                    self._combo_voice.addItem(entry.label, entry.id)

                saved_edge = self._config.tts.edge_voice_id or DEFAULT_EDGE_VOICE_ID
                idx = self._combo_voice.findData(saved_edge)
                if idx < 0 and saved_edge:
                    # Preserve custom voice ID from imported configs even if not in local list
                    self._combo_voice.addItem(saved_edge, saved_edge)
                    idx = self._combo_voice.count() - 1
                self._combo_voice.setCurrentIndex(idx if idx >= 0 else 0)
            else:
                self._btn_browse_edge_voices.setVisible(False)
                self._btn_refresh_voices.setVisible(True)
                self._lbl_tts_engine_hint.setText(
                    "100% 本機離線運作，直接呼叫 Windows 11 OneCore 語音，不需網路連線。"
                )
                self._combo_voice.addItem("系統預設語音", "")
                for voice in self._winrt_voices:
                    self._combo_voice.addItem(voice.format_label(), voice.id)
                idx = self._combo_voice.findData(self._config.tts.voice_id)
                self._combo_voice.setCurrentIndex(idx if idx >= 0 else 0)
        finally:
            self._updating_ui = prev_updating

    def _on_tts_engine_changed(self) -> None:
        if self._updating_ui:
            return
        engine = str(self._combo_tts_engine.currentData() or "edge")
        self._config.tts.engine = engine
        self._repopulate_voice_combo()
        self._update_ready_status()
        self._schedule_save_config()

    def create_edge_voice_browser(self) -> EdgeVoiceBrowserDialog:
        """Create the Edge Voice Browser dialog wired to this window and worker."""

        def _on_catalog_loaded(catalog: list[dict[str, str]]) -> None:
            self._edge_catalog = catalog

        return EdgeVoiceBrowserDialog(
            worker=self._worker,
            config_dir=self._config_dir,
            current_voices=self._edge_voices,
            tts_settings_provider=lambda: self._config.tts.normalized(),
            on_voices_changed=self._on_edge_voices_updated,
            initial_catalog=self._edge_catalog,
            on_catalog_loaded=_on_catalog_loaded,
            parent=self,
        )

    def _open_edge_voice_browser(self) -> None:
        dialog = self.create_edge_voice_browser()
        with self._hotkey_manager.suspend_temporarily():
            dialog.exec()

    def _on_edge_voices_updated(
        self, voices: list[EdgeVoiceEntry], select_voice_id: str | None
    ) -> None:
        self._edge_voices = list(voices)
        if select_voice_id:
            self._config.tts.edge_voice_id = select_voice_id
        elif not any(v.id == self._config.tts.edge_voice_id for v in self._edge_voices):
            self._config.tts.edge_voice_id = (
                self._edge_voices[0].id if self._edge_voices else DEFAULT_EDGE_VOICE_ID
            )
        if self._config.tts.engine == "edge":
            self._repopulate_voice_combo()
        self._schedule_save_config()

    def _on_ocr_setting_changed(self) -> None:
        if self._updating_ui:
            return
        self._config.ocr_language = str(self._combo_ocr_lang.currentData() or "")
        self._config.clean_cjk_spaces = self._chk_clean_cjk.isChecked()
        self._schedule_save_config()

    def _on_tts_setting_changed(self) -> None:
        if self._updating_ui:
            return
        tts = self._config.tts
        selected_voice = str(self._combo_voice.currentData() or "")
        if tts.engine == "edge":
            if selected_voice:
                tts.edge_voice_id = selected_voice
        else:
            tts.voice_id = selected_voice
        tts.rate = self._slider_rate.value() / 100.0
        tts.pitch = self._slider_pitch.value() / 100.0
        tts.volume = self._slider_volume.value() / 100.0
        tts.auto_speak = self._chk_auto_speak.isChecked()
        tts.interrupt_previous = self._chk_interrupt.isChecked()

        self._lbl_rate.setText(f"{tts.rate:.2f}x")
        self._lbl_pitch.setText(f"{tts.pitch:.2f}")
        self._lbl_volume.setText(f"{self._slider_volume.value()}%")
        self._schedule_save_config()

    def _on_ocr_finished(self, result: OcrResult) -> None:
        self._last_ocr_result = result
        self._txt_ocr_result.setPlainText(result.text)
        fallback_note = "｜已自動抗鋸齒重試" if result.used_fallback else ""
        if result.text.strip():
            self.statusBar().showMessage(
                f"OCR 辨識完成（{len(result.text)} 字，語系：{result.language or '自動'}{fallback_note}）"
            )
        else:
            self.statusBar().showMessage(
                f"OCR 完成，但未辨識到任何文字（可嘗試微調影像濾鏡{fallback_note}）"
            )

        size_str = (
            f"{self._processed_image.width}×{self._processed_image.height}"
            if self._processed_image is not None
            else "-"
        )
        mode_str = "抗鋸齒重試 (Fallback)" if result.used_fallback else "標準 (Pass 1)"
        self._lbl_debug_last_ocr.setText(
            f"尺寸：{size_str}｜語系：{result.language or '自動'}｜"
            f"字數：{len(result.text)}｜路徑：{mode_str}"
        )

        auto_ctx = self._pending_auto_save_ctx
        self._pending_auto_save_ctx = None
        if auto_ctx is not None and self._config.capture_archive.auto_save:
            raw_img, proc_img, flt_snapshot = auto_ctx
            self._auto_save_capture_pair(raw_img, proc_img, flt_snapshot, result)

    # ------------------------------------------------------------------
    # Debug Tab: Before/After Capture Saving & Auto-Save Management
    # ------------------------------------------------------------------

    def get_auto_save_dir(self) -> Path:
        """Return the effective directory used for automatic debug capture saving."""
        return resolve_capture_save_dir(
            self._config.capture_archive.save_dir,
            config_dir=self._config_dir,
        )

    def _refresh_capture_archive_ui(self) -> None:
        save_dir = self.get_auto_save_dir()
        self._edit_auto_save_dir.setText(str(save_dir))
        self._edit_auto_save_dir.setToolTip(str(save_dir))
        arc = self._config.capture_archive.normalized()
        count, total_bytes = get_auto_capture_stats(save_dir)
        mb = total_bytes / (1024.0 * 1024.0)
        self._lbl_auto_save_stats.setText(
            f"目前自動保存：{count} 筆 / {mb:.2f} MB（上限 {arc.max_count} 筆 / {arc.max_mb} MB）"
        )
        self._btn_clear_auto_captures.setEnabled(count > 0)

    def _on_capture_archive_setting_changed(self, *_args) -> None:
        if self._updating_ui:
            return
        arc = self._config.capture_archive
        arc.auto_save = self._chk_auto_save_captures.isChecked()
        arc.max_count = self._spin_auto_save_max_count.value()
        arc.max_mb = self._spin_auto_save_max_mb.value()
        self._config.capture_archive = arc.normalized()
        prune_auto_captures(
            self.get_auto_save_dir(),
            max_count=self._config.capture_archive.max_count,
            max_mb=self._config.capture_archive.max_mb,
        )
        self._refresh_capture_archive_ui()
        self._schedule_save_config()

    def _choose_auto_save_dir(self) -> None:
        current = self.get_auto_save_dir()
        start_dir = str(current if current.exists() else current.parent)
        with self._hotkey_manager.suspend_temporarily():
            chosen = QFileDialog.getExistingDirectory(
                self, "選擇自動保存資料夾", start_dir
            )
        if not chosen:
            return
        self._config.capture_archive.save_dir = chosen
        self._config.capture_archive = self._config.capture_archive.normalized()
        self._refresh_capture_archive_ui()
        self._persist_config_now()
        self.statusBar().showMessage(f"已變更自動保存路徑：{chosen}")

    def _reset_auto_save_dir(self) -> None:
        self._config.capture_archive.save_dir = ""
        self._config.capture_archive = self._config.capture_archive.normalized()
        self._refresh_capture_archive_ui()
        self._persist_config_now()
        self.statusBar().showMessage(
            f"已還原預設自動保存路徑：{self.get_auto_save_dir()}"
        )

    def _open_auto_save_dir(self) -> None:
        save_dir = self.get_auto_save_dir()
        try:
            save_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            QMessageBox.warning(self, "無法開啟資料夾", str(exc))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(save_dir)))

    def clear_auto_saved_captures(self) -> tuple[int, int]:
        """Delete all auto-saved Before/After captures and refresh usage statistics."""
        save_dir = self.get_auto_save_dir()
        removed_count, removed_bytes = clear_auto_captures(save_dir)
        self._refresh_capture_archive_ui()
        mb = removed_bytes / (1024.0 * 1024.0)
        if removed_count > 0:
            self.statusBar().showMessage(
                f"已清空 {removed_count} 筆自動保存截圖（釋放 {mb:.2f} MB）"
            )
        else:
            self.statusBar().showMessage("自動保存資料夾目前沒有可清空的檔案")
        return removed_count, removed_bytes

    def save_current_capture_pair(
        self, target_dir: Path
    ) -> SavedCaptureBundle | None:
        """Save the current raw & processed preview images + OCR metadata into ``target_dir``."""
        if self._raw_image is None:
            self.statusBar().showMessage("目前沒有可保存的截圖")
            return None
        bundle = save_capture_pair(
            save_dir=target_dir,
            before_image=self._raw_image,
            after_image=self._processed_image,
            source="manual",
            ocr_text=self._txt_ocr_result.toPlainText(),
            ocr_language=(
                self._last_ocr_result.language
                if self._last_ocr_result is not None
                else self._config.ocr_language
            ),
            used_fallback=(
                self._last_ocr_result.used_fallback
                if self._last_ocr_result is not None
                else False
            ),
            filter_settings=self._config.image_filter.normalized(),
        )
        self._config.capture_archive.last_manual_dir = str(target_dir)
        self._schedule_save_config()
        self._lbl_manual_save_status.setText(
            f"已儲存：{bundle.stem}_before.png / _after.png / _meta.json\n位置：{target_dir}"
        )
        self.statusBar().showMessage(
            f"已儲存截圖 Before/After：{bundle.before_path.name}（{target_dir}）"
        )
        self._refresh_capture_archive_ui()
        return bundle

    def _save_capture_pair_dialog(self) -> None:
        if self._raw_image is None:
            self.statusBar().showMessage("目前沒有可保存的截圖")
            return
        last_dir = self._config.capture_archive.last_manual_dir
        if last_dir and Path(last_dir).is_dir():
            start_dir = last_dir
        else:
            auto_dir = self.get_auto_save_dir()
            start_dir = str(auto_dir if auto_dir.is_dir() else auto_dir.parent)
        with self._hotkey_manager.suspend_temporarily():
            chosen = QFileDialog.getExistingDirectory(
                self, "選擇保存截圖（Before / After）的資料夾", start_dir
            )
        if not chosen:
            return
        try:
            self.save_current_capture_pair(Path(chosen))
        except Exception as exc:
            QMessageBox.warning(self, "儲存截圖失敗", str(exc))

    def _auto_save_capture_pair(
        self,
        raw_img: Image.Image,
        proc_img: Image.Image,
        filter_snapshot: ImageFilterSettings,
        result: OcrResult,
    ) -> None:
        save_dir = self.get_auto_save_dir()
        arc = self._config.capture_archive.normalized()
        try:
            save_capture_pair(
                save_dir=save_dir,
                before_image=raw_img,
                after_image=proc_img,
                source="auto",
                ocr_text=result.text,
                ocr_language=result.language,
                used_fallback=result.used_fallback,
                filter_settings=filter_snapshot,
            )
            prune_auto_captures(
                save_dir,
                max_count=arc.max_count,
                max_mb=arc.max_mb,
            )
            self._refresh_capture_archive_ui()
        except Exception as exc:
            self.statusBar().showMessage(f"自動保存截圖失敗：{exc}")

    def _on_tts_started(self, text: str) -> None:
        self._set_playback_controls(speaking=True, paused=False)
        preview = text.replace("\n", " ")[:24]
        self.statusBar().showMessage(f"正在朗讀：{preview}...")

    def _on_tts_status(self, message: str) -> None:
        if self._is_speaking and not self._is_paused:
            self.statusBar().showMessage(message)

    def _on_tts_finished(self) -> None:
        self._set_playback_controls(speaking=False, paused=False)
        self.statusBar().showMessage("朗讀完成")

    def _on_worker_error(self, message: str) -> None:
        self._set_playback_controls(speaking=False, paused=False)
        self.statusBar().showMessage(f"錯誤：{message}")
        if not self.isVisible():
            self._tray.notify("執行發生錯誤", message)

    def _speak_ocr_textbox(self) -> None:
        text = self._txt_ocr_result.toPlainText().strip()
        if not text:
            self.statusBar().showMessage("目前沒有可朗讀的文字")
            return
        self._worker.submit_speak(
            text=text,
            tts_settings=self._config.tts.normalized(),
            on_started=lambda t: self._bridge.tts_started.emit(t),
            on_finished=lambda: self._bridge.tts_finished.emit(),
            on_error=lambda err: self._bridge.worker_error.emit(err),
            on_status=lambda msg: self._bridge.tts_status.emit(msg),
        )

    def _test_speak(self) -> None:
        text = self._txt_tts_test.text().strip()
        if not text:
            return
        self._worker.submit_speak(
            text=text,
            tts_settings=self._config.tts.normalized(),
            on_started=lambda t: self._bridge.tts_started.emit(t),
            on_finished=lambda: self._bridge.tts_finished.emit(),
            on_error=lambda err: self._bridge.worker_error.emit(err),
            on_status=lambda msg: self._bridge.tts_status.emit(msg),
        )

    def toggle_pause_speaking(self) -> None:
        """Pause or resume active TTS playback."""
        new_paused = self._worker.toggle_pause_speaking()
        if new_paused is None:
            self._set_playback_controls(speaking=False, paused=False)
            return
        self._set_playback_controls(speaking=True, paused=new_paused)
        self.statusBar().showMessage("已暫停朗讀" if new_paused else "已繼續朗讀")

    def stop_speaking(self) -> None:
        self._worker.stop_speaking()
        self._set_playback_controls(speaking=False, paused=False)
        self.statusBar().showMessage("已停止朗讀")

    def save_text_to_mp3(self, text: str, dest_path: Path) -> bool:
        """Export text to an MP3 file via Edge TTS (reusing cache when available)."""
        content = (text or "").strip()
        if not content:
            self.statusBar().showMessage("目前沒有可匯出為 MP3 的文字")
            return False
        if self._is_saving_mp3:
            return False
        self._is_saving_mp3 = True
        self._btn_save_mp3.setEnabled(False)
        self.statusBar().showMessage("正在匯出 MP3...")
        self._worker.submit_save_mp3(
            text=content,
            tts_settings=self._config.tts.normalized(),
            output_path=dest_path,
            on_done=lambda saved: self._bridge.mp3_saved.emit(str(saved)),
            on_error=lambda err: self._bridge.mp3_save_error.emit(err),
        )
        return True

    def _save_ocr_mp3_dialog(self) -> None:
        text = self._txt_ocr_result.toPlainText().strip()
        if not text:
            self.statusBar().showMessage("目前沒有可匯出為 MP3 的文字")
            return
        with self._hotkey_manager.suspend_temporarily():
            path, _ = QFileDialog.getSaveFileName(
                self,
                "儲存 MP3 語音檔",
                "edge_tts.mp3",
                "MP3 音訊檔 (*.mp3)",
            )
        if not path:
            return
        self.save_text_to_mp3(text, Path(path))

    def _on_mp3_saved(self, saved_path: str) -> None:
        self._is_saving_mp3 = False
        self._btn_save_mp3.setEnabled(True)
        self.statusBar().showMessage(f"已成功儲存 MP3：{Path(saved_path).name}")

    def _on_mp3_save_error(self, error_message: str) -> None:
        self._is_saving_mp3 = False
        self._btn_save_mp3.setEnabled(True)
        self.statusBar().showMessage(f"儲存 MP3 失敗：{error_message}")
        QMessageBox.warning(self, "儲存 MP3 失敗", error_message)

    def _copy_ocr_text(self) -> None:
        text = self._txt_ocr_result.toPlainText()
        if text:
            QApplication.clipboard().setText(text)
            self.statusBar().showMessage("已複製辨識文字到剪貼簿")

    # ------------------------------------------------------------------
    # Hotkeys & System Tray
    # ------------------------------------------------------------------

    @staticmethod
    def _portable_seq(edit: QKeySequenceEdit) -> str:
        return edit.keySequence().toString(QKeySequence.SequenceFormat.PortableText).strip()

    def _apply_hotkeys(self, show_status: bool = True) -> None:
        hk = HotkeySettings(
            capture_region=self._portable_seq(self._hk_capture),
            set_default_region=self._portable_seq(self._hk_set_default),
            capture_default_region=self._portable_seq(self._hk_cap_default),
            stop_speaking=self._portable_seq(self._hk_stop),
        )
        self._config.hotkeys = hk
        results = self._hotkey_manager.register_all(hk.as_action_map())
        self._tray.update_hotkey_labels(
            hk.capture_region,
            hk.set_default_region,
            hk.capture_default_region,
            hk.stop_speaking,
        )

        errors = [f"{k}: {err}" for k, err in results.items() if err]
        if errors:
            summary = "部分快捷鍵註冊失敗：\n" + "\n".join(errors)
            self._lbl_hk_status.setStyleSheet("color: #fca5a5;")
            self._lbl_hk_status.setText(summary)
            if show_status:
                self.statusBar().showMessage("部分快捷鍵註冊失敗，請檢查衝突")
        elif self._hotkey_manager.is_paused:
            self._lbl_hk_status.setStyleSheet("color: #fcd34d;")
            self._lbl_hk_status.setText(
                "快捷鍵已儲存，目前處於暫停狀態（可由系統匣點選「恢復快捷鍵 (Resume)」）。"
            )
            if show_status:
                self.statusBar().showMessage("快捷鍵已儲存（目前暫停中）")
        else:
            self._lbl_hk_status.setStyleSheet("color: #86efac;")
            self._lbl_hk_status.setText("所有全域快捷鍵已成功註冊並生效。")
            if show_status:
                self.statusBar().showMessage("全域快捷鍵已更新")

        self._persist_config_now()

    def pause_hotkeys(self) -> None:
        """Disable and unregister global hotkeys until resumed."""
        self._hotkey_manager.pause()
        self._tray.set_hotkeys_paused(True)
        self._lbl_hk_status.setStyleSheet("color: #fcd34d;")
        self._lbl_hk_status.setText(
            "全域快捷鍵已暫停（請在系統匣右鍵選單點選「恢復快捷鍵 (Resume)」重新啟用）。"
        )
        self.statusBar().showMessage("全域快捷鍵已暫停 (Paused)")
        self._tray.notify("已暫停快捷鍵", "所有全域快捷鍵已暫時停用，可由系統匣選單恢復。")

    def resume_hotkeys(self) -> None:
        """Re-enable and re-register global hotkeys."""
        results = self._hotkey_manager.resume()
        self._tray.set_hotkeys_paused(False)
        errors = [f"{k}: {err}" for k, err in results.items() if err]
        if errors:
            summary = "恢復快捷鍵時部分註冊失敗：\n" + "\n".join(errors)
            self._lbl_hk_status.setStyleSheet("color: #fca5a5;")
            self._lbl_hk_status.setText(summary)
            self.statusBar().showMessage("恢復快捷鍵時部分失敗，請檢查衝突")
            self._tray.notify("快捷鍵部分恢復失敗", summary)
        else:
            self._lbl_hk_status.setStyleSheet("color: #86efac;")
            self._lbl_hk_status.setText("所有全域快捷鍵已恢復並生效。")
            self.statusBar().showMessage("全域快捷鍵已恢復 (Resumed)")
            self._tray.notify("已恢復快捷鍵", "所有全域快捷鍵已重新啟用。")

    def _reset_default_hotkeys(self) -> None:
        defaults = HotkeySettings()
        self._hk_capture.setKeySequence(QKeySequence(defaults.capture_region))
        self._hk_set_default.setKeySequence(QKeySequence(defaults.set_default_region))
        self._hk_cap_default.setKeySequence(
            QKeySequence(defaults.capture_default_region)
        )
        self._hk_stop.setKeySequence(QKeySequence(defaults.stop_speaking))
        self._apply_hotkeys(show_status=True)

    def _on_tray_setting_changed(self) -> None:
        if self._updating_ui:
            return
        self._config.minimize_to_tray = self._chk_min_to_tray.isChecked()
        self._config.start_minimized = self._chk_start_min.isChecked()
        self._schedule_save_config()

    def _update_right_panel_max_width(self) -> None:
        """Allow user to resize the right tabs panel up to ~40% of the window width."""
        max_w = max(380, int(self.width() * 0.40))
        self._right_tabs.setMaximumWidth(max_w)

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        self._update_right_panel_max_width()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape and self._btn_eyedropper.isChecked():
            self._btn_eyedropper.setChecked(False)
            self.statusBar().showMessage("已結束吸色模式")
            return
        if (
            event.key() == Qt.Key.Key_Tab
            and (event.modifiers() & Qt.KeyboardModifier.ControlModifier)
            and self._config.preview_layout in ("raw_only", "processed_only")
        ):
            self._toggle_single_preview_tab()
            event.accept()
            return
        super().keyPressEvent(event)

    def hide_to_tray(self) -> None:
        self._hide_hover_preview()
        if self._btn_eyedropper.isChecked():
            self._btn_eyedropper.setChecked(False)
        self.hide()
        if not self._tray_hint_shown:
            self._tray_hint_shown = True
            self._tray.notify(
                "已縮小到系統匣",
                "程式仍在背景常駐，全域快捷鍵可直接使用；雙擊圖示可還原視窗。",
            )

    def restore_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def quit_application(self) -> None:
        self._force_quit = True
        self._hide_hover_preview()
        self._drag_throttle_timer.stop()
        self._preview_debounce_timer.stop()
        self._ocr_debounce_timer.stop()
        self._close_all_color_editors()
        self._preview_raw.set_eyedropper_enabled(False)
        self._persist_config_now()
        self._hotkey_manager.cleanup()
        self._worker.shutdown()
        self._tray.hide()
        QApplication.quit()

    def closeEvent(self, event: QCloseEvent) -> None:
        if not self._force_quit and self._config.minimize_to_tray:
            event.ignore()
            self.hide_to_tray()
            return
        self.quit_application()
        event.accept()
