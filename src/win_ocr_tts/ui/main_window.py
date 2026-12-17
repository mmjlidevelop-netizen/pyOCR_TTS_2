"""Main PySide6 window for Windows 11 offline Screenshot + OCR + TTS."""

from __future__ import annotations

from importlib import resources
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QEvent, QObject, QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import (
    QCloseEvent,
    QColor,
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
from ..config import (
    DEFAULT_EDGE_VOICE_ID,
    MAX_TARGET_COLORS,
    AppConfig,
    CaptureRegion,
    HotkeySettings,
    TargetColorRule,
    get_default_config_path,
    load_config_strict,
    rgb_chroma_int,
    rgb_luma_int,
    rgb_to_hsv_int,
    save_config,
)
from ..edge_voices import EdgeVoiceEntry, load_edge_voices
from ..hotkeys import GlobalHotkeyManager
from ..image_processing import process_image, sample_pixel_rgb
from ..ocr import OcrLanguageInfo, OcrResult
from ..tts import VoiceInfo
from ..worker import WinRTWorker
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
        self._active_overlay: RegionSelectorOverlay | None = None
        self._overlay_pending = False
        self._restore_after_overlay = False
        self._tray_hint_shown = False
        self._force_quit = False
        self._updating_ui = False
        self._eyedropper_replace_index: int | None = None
        self._selected_color_index: int = 0

        self._winrt_voices: list[VoiceInfo] = []
        self._edge_voices, _edge_warn = load_edge_voices(self._config_dir)
        self._edge_catalog: list[dict[str, str]] | None = None
        self._is_speaking = False
        self._is_paused = False
        self._is_saving_mp3 = False

        self._bridge = _WorkerSignalBridge(self)
        self._bridge.capabilities_loaded.connect(self._on_capabilities_loaded)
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

        # Filter Settings Group
        filter_group = QGroupBox("影像濾鏡前處理")
        fg_layout = QVBoxLayout(filter_group)
        fg_layout.setSpacing(8)

        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("濾鏡模式："))
        self._combo_filter_mode = QComboBox()
        self._combo_filter_mode.addItem("只保留白色文字（亮度＋低彩度過濾）", "white_text")
        self._combo_filter_mode.addItem("只保留黑色文字（暗度＋低彩度過濾）", "black_text")
        self._combo_filter_mode.addItem(
            "保留自訂顏色文字 RGB（最多 8 色＋每色微調）", "target_color"
        )
        self._combo_filter_mode.addItem(
            "保留自訂顏色文字 HSV（最多 8 色＋每色微調）", "target_color_hsv"
        )
        self._combo_filter_mode.addItem("關閉（原圖直接辨識）", "none")
        self._combo_filter_mode.currentIndexChanged.connect(
            self._on_filter_mode_changed
        )
        mode_row.addWidget(self._combo_filter_mode, stretch=1)
        fg_layout.addLayout(mode_row)

        self._filter_stack = QStackedWidget()

        # Page 0: white_text
        white_page = QWidget()
        white_form = QFormLayout(white_page)
        white_form.setContentsMargins(0, 4, 0, 0)

        self._slider_white_brightness, self._lbl_white_brightness = self._make_slider(
            0, 255, 205
        )
        self._slider_white_brightness.valueChanged.connect(self._on_filter_param_changed)
        white_form.addRow(
            "最小亮度 (過濾暗處)：",
            self._wrap_slider(self._slider_white_brightness, self._lbl_white_brightness),
        )

        self._slider_white_sat, self._lbl_white_sat = self._make_slider(0, 255, 255)
        self._slider_white_sat.valueChanged.connect(self._on_filter_param_changed)
        white_form.addRow(
            "最大彩度 (濾除彩色雜訊)：",
            self._wrap_slider(self._slider_white_sat, self._lbl_white_sat),
        )
        self._filter_stack.addWidget(white_page)

        # Page 1: black_text
        black_page = QWidget()
        black_form = QFormLayout(black_page)
        black_form.setContentsMargins(0, 4, 0, 0)

        self._slider_black_brightness, self._lbl_black_brightness = self._make_slider(
            0, 255, 20
        )
        self._slider_black_brightness.valueChanged.connect(self._on_filter_param_changed)
        black_form.addRow(
            "最大亮度 (過濾亮處)：",
            self._wrap_slider(self._slider_black_brightness, self._lbl_black_brightness),
        )

        self._slider_black_sat, self._lbl_black_sat = self._make_slider(0, 255, 20)
        self._slider_black_sat.valueChanged.connect(self._on_filter_param_changed)
        black_form.addRow(
            "最大彩度 (濾除彩色雜訊)：",
            self._wrap_slider(self._slider_black_sat, self._lbl_black_sat),
        )
        self._filter_stack.addWidget(black_page)

        # Page 2: Shared custom color list (up to 8 colors + magnifier eyedropper)
        # Used by both target_color (RGB) and target_color_hsv (HSV) modes.
        color_page = QWidget()
        color_layout = QVBoxLayout(color_page)
        color_layout.setContentsMargins(0, 4, 0, 0)
        color_layout.setSpacing(6)

        color_ctrl_row = QHBoxLayout()
        self._lbl_color_count = QLabel(f"已保留顏色 (1 / {MAX_TARGET_COLORS})：")
        color_ctrl_row.addWidget(self._lbl_color_count)

        self._btn_eyedropper = QPushButton("點原圖吸色（放大鏡）")
        self._btn_eyedropper.setCheckable(True)
        self._btn_eyedropper.toggled.connect(self._on_eyedropper_toggled)
        color_ctrl_row.addWidget(self._btn_eyedropper)

        self._btn_add_color = QPushButton("＋ 新增顏色...")
        self._btn_add_color.clicked.connect(self._add_color_via_dialog)
        color_ctrl_row.addWidget(self._btn_add_color)

        self._btn_clear_colors = QPushButton("清空")
        self._btn_clear_colors.clicked.connect(self._clear_target_colors)
        color_ctrl_row.addWidget(self._btn_clear_colors)
        color_ctrl_row.addStretch(1)
        color_layout.addLayout(color_ctrl_row)

        self._color_chips_widget = QWidget()
        self._color_grid = QGridLayout(self._color_chips_widget)
        self._color_grid.setContentsMargins(0, 2, 0, 2)
        self._color_grid.setSpacing(6)
        color_layout.addWidget(self._color_chips_widget)

        # Compact per-color parameter editor card (ScrubSpinBox + ScrubLabel)
        param_card = QFrame()
        param_card.setObjectName("colorParamCard")
        param_card_layout = QVBoxLayout(param_card)
        param_card_layout.setContentsMargins(8, 6, 8, 6)
        param_card_layout.setSpacing(5)

        sel_header = QHBoxLayout()
        sel_header.setSpacing(6)
        self._lbl_selected_swatch = QLabel()
        self._lbl_selected_swatch.setFixedSize(16, 16)
        self._lbl_selected_swatch.setStyleSheet(
            "background-color: #ffffff; border: 1px solid #94a3b8; border-radius: 3px;"
        )
        sel_header.addWidget(self._lbl_selected_swatch)

        self._lbl_selected_info = QLabel("選中顏色 #1")
        self._lbl_selected_info.setStyleSheet(
            "border: none; background: transparent; font-size: 12px; color: #e2e8f0;"
        )
        sel_header.addWidget(self._lbl_selected_info, stretch=1)

        self._btn_reset_color_rule = QPushButton("重設此色")
        self._btn_reset_color_rule.setStyleSheet("padding: 2px 8px; font-size: 11px;")
        self._btn_reset_color_rule.setToolTip("將目前選中顏色的參數還原為預設值")
        self._btn_reset_color_rule.clicked.connect(self._reset_selected_color_rule)
        sel_header.addWidget(self._btn_reset_color_rule)
        param_card_layout.addLayout(sel_header)

        self._color_param_stack = QStackedWidget()
        self._color_param_stack.setStyleSheet("background: transparent;")

        # Sub-page 0: RGB per-color parameters
        rgb_param_page = QWidget()
        rgb_param_layout = QVBoxLayout(rgb_param_page)
        rgb_param_layout.setContentsMargins(0, 0, 0, 0)
        rgb_param_layout.setSpacing(4)

        self._spin_rgb_tol = ScrubSpinBox(0, 255, 45, fast_step=10)
        self._spin_rgb_min_b = ScrubSpinBox(0, 255, 0, fast_step=10)
        self._spin_rgb_max_b = ScrubSpinBox(0, 255, 255, fast_step=10)
        self._spin_rgb_min_s = ScrubSpinBox(0, 255, 0, fast_step=10)
        self._spin_rgb_max_s = ScrubSpinBox(0, 255, 255, fast_step=10)

        self._spin_rgb_tol.valueChanged.connect(
            lambda _v: self._on_rgb_rule_param_changed("tol")
        )
        self._spin_rgb_min_b.valueChanged.connect(
            lambda _v: self._on_rgb_rule_param_changed("min_b")
        )
        self._spin_rgb_max_b.valueChanged.connect(
            lambda _v: self._on_rgb_rule_param_changed("max_b")
        )
        self._spin_rgb_min_s.valueChanged.connect(
            lambda _v: self._on_rgb_rule_param_changed("min_s")
        )
        self._spin_rgb_max_s.valueChanged.connect(
            lambda _v: self._on_rgb_rule_param_changed("max_s")
        )

        rgb_row1 = QHBoxLayout()
        rgb_row1.setSpacing(6)
        rgb_row1.addWidget(
            ScrubLabel(
                "色彩容差",
                self._spin_rgb_tol,
                on_double_click=lambda: self._spin_rgb_tol.setValue(45),
            )
        )
        rgb_row1.addWidget(self._spin_rgb_tol)
        rgb_hint = QLabel("提示：點擊色票切換編輯，可輸入、滾輪(Shift×10)或拖曳標籤微調")
        rgb_hint.setObjectName("hintLabel")
        rgb_hint.setStyleSheet(
            "border: none; background: transparent; color: #94a3b8; font-size: 11px;"
        )
        rgb_row1.addWidget(rgb_hint, stretch=1)
        rgb_param_layout.addLayout(rgb_row1)

        rgb_row2 = QHBoxLayout()
        rgb_row2.setSpacing(4)
        rgb_row2.addWidget(
            ScrubLabel(
                "亮度最小",
                self._spin_rgb_min_b,
                on_double_click=lambda: self._spin_rgb_min_b.setValue(0),
            )
        )
        rgb_row2.addWidget(self._spin_rgb_min_b)
        rgb_tilde_b = QLabel("~")
        rgb_tilde_b.setStyleSheet("border: none; background: transparent; color: #94a3b8;")
        rgb_row2.addWidget(rgb_tilde_b)
        rgb_row2.addWidget(
            ScrubLabel(
                "最大",
                self._spin_rgb_max_b,
                on_double_click=lambda: self._spin_rgb_max_b.setValue(255),
            )
        )
        rgb_row2.addWidget(self._spin_rgb_max_b)
        rgb_row2.addSpacing(12)
        rgb_row2.addWidget(
            ScrubLabel(
                "彩度最小",
                self._spin_rgb_min_s,
                on_double_click=lambda: self._spin_rgb_min_s.setValue(0),
            )
        )
        rgb_row2.addWidget(self._spin_rgb_min_s)
        rgb_tilde_s = QLabel("~")
        rgb_tilde_s.setStyleSheet("border: none; background: transparent; color: #94a3b8;")
        rgb_row2.addWidget(rgb_tilde_s)
        rgb_row2.addWidget(
            ScrubLabel(
                "最大",
                self._spin_rgb_max_s,
                on_double_click=lambda: self._spin_rgb_max_s.setValue(255),
            )
        )
        rgb_row2.addWidget(self._spin_rgb_max_s)
        rgb_row2.addStretch(1)
        rgb_param_layout.addLayout(rgb_row2)
        self._color_param_stack.addWidget(rgb_param_page)

        # Sub-page 1: HSV per-color parameters
        hsv_param_page = QWidget()
        hsv_param_layout = QVBoxLayout(hsv_param_page)
        hsv_param_layout.setContentsMargins(0, 0, 0, 0)
        hsv_param_layout.setSpacing(4)

        self._spin_hsv_hue = ScrubSpinBox(0, 180, 18, suffix="°", fast_step=10)
        self._spin_hsv_min_s = ScrubSpinBox(0, 100, 0, suffix="%", fast_step=5)
        self._spin_hsv_max_s = ScrubSpinBox(0, 100, 100, suffix="%", fast_step=5)
        self._spin_hsv_min_v = ScrubSpinBox(0, 100, 0, suffix="%", fast_step=5)
        self._spin_hsv_max_v = ScrubSpinBox(0, 100, 100, suffix="%", fast_step=5)

        self._spin_hsv_hue.valueChanged.connect(
            lambda _v: self._on_hsv_rule_param_changed("hue")
        )
        self._spin_hsv_min_s.valueChanged.connect(
            lambda _v: self._on_hsv_rule_param_changed("min_s")
        )
        self._spin_hsv_max_s.valueChanged.connect(
            lambda _v: self._on_hsv_rule_param_changed("max_s")
        )
        self._spin_hsv_min_v.valueChanged.connect(
            lambda _v: self._on_hsv_rule_param_changed("min_v")
        )
        self._spin_hsv_max_v.valueChanged.connect(
            lambda _v: self._on_hsv_rule_param_changed("max_v")
        )

        hsv_row1 = QHBoxLayout()
        hsv_row1.setSpacing(6)
        hsv_row1.addWidget(
            ScrubLabel(
                "色相容差 ±",
                self._spin_hsv_hue,
                on_double_click=self._reset_selected_color_rule,
            )
        )
        hsv_row1.addWidget(self._spin_hsv_hue)
        self._lbl_hsv_hue_hint = QLabel("環狀比對色相（180° = 不限色相，適用黑白灰）")
        self._lbl_hsv_hue_hint.setStyleSheet(
            "border: none; background: transparent; color: #94a3b8; font-size: 11px;"
        )
        hsv_row1.addWidget(self._lbl_hsv_hue_hint, stretch=1)
        hsv_param_layout.addLayout(hsv_row1)

        hsv_row2 = QHBoxLayout()
        hsv_row2.setSpacing(4)
        hsv_row2.addWidget(
            ScrubLabel(
                "飽和最小",
                self._spin_hsv_min_s,
                on_double_click=lambda: self._spin_hsv_min_s.setValue(0),
            )
        )
        hsv_row2.addWidget(self._spin_hsv_min_s)
        hsv_tilde_s = QLabel("~")
        hsv_tilde_s.setStyleSheet("border: none; background: transparent; color: #94a3b8;")
        hsv_row2.addWidget(hsv_tilde_s)
        hsv_row2.addWidget(
            ScrubLabel(
                "最大",
                self._spin_hsv_max_s,
                on_double_click=lambda: self._spin_hsv_max_s.setValue(100),
            )
        )
        hsv_row2.addWidget(self._spin_hsv_max_s)
        hsv_row2.addSpacing(12)
        hsv_row2.addWidget(
            ScrubLabel(
                "明度最小",
                self._spin_hsv_min_v,
                on_double_click=lambda: self._spin_hsv_min_v.setValue(0),
            )
        )
        hsv_row2.addWidget(self._spin_hsv_min_v)
        hsv_tilde_v = QLabel("~")
        hsv_tilde_v.setStyleSheet("border: none; background: transparent; color: #94a3b8;")
        hsv_row2.addWidget(hsv_tilde_v)
        hsv_row2.addWidget(
            ScrubLabel(
                "最大",
                self._spin_hsv_max_v,
                on_double_click=lambda: self._spin_hsv_max_v.setValue(100),
            )
        )
        hsv_row2.addWidget(self._spin_hsv_max_v)
        hsv_row2.addStretch(1)
        hsv_param_layout.addLayout(hsv_row2)
        self._color_param_stack.addWidget(hsv_param_page)

        param_card_layout.addWidget(self._color_param_stack)
        color_layout.addWidget(param_card)
        self._filter_stack.addWidget(color_page)

        # Page 3: none
        none_page = QWidget()
        none_layout = QVBoxLayout(none_page)
        none_layout.setContentsMargins(0, 6, 0, 0)
        hint = QLabel("已關閉影像濾鏡，將直接使用原始截圖進行 Windows OCR 辨識。")
        hint.setObjectName("hintLabel")
        hint.setWordWrap(True)
        none_layout.addWidget(hint)
        none_layout.addStretch(1)
        self._filter_stack.addWidget(none_page)

        fg_layout.addWidget(self._filter_stack)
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
            idx = self._combo_filter_mode.findData(flt.mode)
            self._combo_filter_mode.setCurrentIndex(idx if idx >= 0 else 0)
            self._sync_filter_stack(flt.mode)

            self._slider_white_brightness.setValue(flt.white_min_brightness)
            self._lbl_white_brightness.setText(str(flt.white_min_brightness))
            self._slider_white_sat.setValue(flt.white_max_saturation)
            self._lbl_white_sat.setText(str(flt.white_max_saturation))
            self._slider_black_brightness.setValue(flt.black_max_brightness)
            self._lbl_black_brightness.setText(str(flt.black_max_brightness))
            self._slider_black_sat.setValue(flt.black_max_saturation)
            self._lbl_black_sat.setText(str(flt.black_max_saturation))
            self._selected_color_index = (
                min(self._selected_color_index, len(flt.color_rules) - 1)
                if flt.color_rules
                else 0
            )
            self._rebuild_color_chips()
            self._sync_selected_color_editor()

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
        finally:
            self._updating_ui = False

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
    # Image Filter, Multi-Color Chips (up to 8) & Magnifier Eyedropper
    # ------------------------------------------------------------------

    def _sync_filter_stack(self, mode: str) -> None:
        page_map = {
            "white_text": 0,
            "black_text": 1,
            "target_color": 2,
            "target_color_hsv": 2,
            "none": 3,
        }
        self._filter_stack.setCurrentIndex(page_map.get(mode, 0))
        if mode == "target_color":
            self._color_param_stack.setCurrentIndex(0)
            self._sync_selected_color_editor()
        elif mode == "target_color_hsv":
            self._color_param_stack.setCurrentIndex(1)
            self._sync_selected_color_editor()
        if mode not in ("target_color", "target_color_hsv") and self._btn_eyedropper.isChecked():
            self._btn_eyedropper.setChecked(False)

    def _on_filter_mode_changed(self) -> None:
        if self._updating_ui:
            return
        mode = str(self._combo_filter_mode.currentData() or "white_text")
        self._config.image_filter.mode = mode
        self._sync_filter_stack(mode)
        self._refresh_filtered_preview()
        self._schedule_save_config()

    def _on_filter_param_changed(self) -> None:
        if self._updating_ui:
            return
        flt = self._config.image_filter
        flt.white_min_brightness = self._slider_white_brightness.value()
        flt.white_max_saturation = self._slider_white_sat.value()
        flt.black_max_brightness = self._slider_black_brightness.value()
        flt.black_max_saturation = self._slider_black_sat.value()

        self._lbl_white_brightness.setText(str(flt.white_min_brightness))
        self._lbl_white_sat.setText(str(flt.white_max_saturation))
        self._lbl_black_brightness.setText(str(flt.black_max_brightness))
        self._lbl_black_sat.setText(str(flt.black_max_saturation))

        self._refresh_filtered_preview()
        self._schedule_save_config()

    def _get_selected_color_rule(self) -> TargetColorRule | None:
        rules = self._config.image_filter.color_rules
        if not rules:
            return None
        if not (0 <= self._selected_color_index < len(rules)):
            self._selected_color_index = 0
        return rules[self._selected_color_index]

    def select_target_color(self, index: int) -> None:
        """Select a color chip by index to inspect/tune its RGB & HSV parameters."""
        rules = self._config.image_filter.color_rules
        if not (0 <= index < len(rules)):
            return
        self._selected_color_index = index
        self._rebuild_color_chips()
        self._sync_selected_color_editor()

    def _sync_selected_color_editor(self) -> None:
        rule = self._get_selected_color_rule()
        is_hsv = self._config.image_filter.mode == "target_color_hsv"
        self._btn_reset_color_rule.setText("智慧重設" if is_hsv else "重設此色")

        all_spins = (
            self._spin_rgb_tol,
            self._spin_rgb_min_b,
            self._spin_rgb_max_b,
            self._spin_rgb_min_s,
            self._spin_rgb_max_s,
            self._spin_hsv_hue,
            self._spin_hsv_min_s,
            self._spin_hsv_max_s,
            self._spin_hsv_min_v,
            self._spin_hsv_max_v,
        )

        prev_updating = self._updating_ui
        self._updating_ui = True
        try:
            if rule is None:
                self._lbl_selected_swatch.setStyleSheet(
                    "background-color: #1e293b; border: 1px dashed #475569; border-radius: 3px;"
                )
                self._lbl_selected_info.setText("尚未選取顏色，請先新增或吸取至少一個顏色")
                self._btn_reset_color_rule.setEnabled(False)
                for sp in all_spins:
                    sp.setEnabled(False)
                return

            r, g, b = rule.rgb
            self._lbl_selected_swatch.setStyleSheet(
                f"background-color: rgb({r}, {g}, {b}); border: 1px solid #94a3b8; border-radius: 3px;"
            )
            slot_no = self._selected_color_index + 1
            if is_hsv:
                h, s, v = rgb_to_hsv_int(r, g, b)
                self._lbl_selected_info.setText(
                    f"選中 #{slot_no}：RGB({r},{g},{b})｜H {h}° / S {s}% / V {v}%"
                )
            else:
                luma = rgb_luma_int(r, g, b)
                chroma = rgb_chroma_int(r, g, b)
                self._lbl_selected_info.setText(
                    f"選中 #{slot_no}：RGB({r},{g},{b})｜亮度 {luma}｜彩度 {chroma}"
                )

            self._btn_reset_color_rule.setEnabled(True)
            for sp in all_spins:
                sp.setEnabled(True)

            self._spin_rgb_tol.setValue(rule.rgb_tolerance)
            self._spin_rgb_min_b.setValue(rule.rgb_min_brightness)
            self._spin_rgb_max_b.setValue(rule.rgb_max_brightness)
            self._spin_rgb_min_s.setValue(rule.rgb_min_saturation)
            self._spin_rgb_max_s.setValue(rule.rgb_max_saturation)

            self._spin_hsv_hue.setValue(rule.hsv_hue_tolerance)
            self._spin_hsv_min_s.setValue(rule.hsv_min_saturation)
            self._spin_hsv_max_s.setValue(rule.hsv_max_saturation)
            self._spin_hsv_min_v.setValue(rule.hsv_min_value)
            self._spin_hsv_max_v.setValue(rule.hsv_max_value)
            self._update_hsv_hue_hint(rule.hsv_hue_tolerance)
        finally:
            self._updating_ui = prev_updating

    def _update_hsv_hue_hint(self, hue_tol: int) -> None:
        if hue_tol >= 180:
            self._lbl_hsv_hue_hint.setText("目前：不限色相（純由飽和度＋明度篩選，適用黑白灰）")
        else:
            self._lbl_hsv_hue_hint.setText(
                f"環狀比對 H ± {hue_tol}°（調到 180° 可忽略色相）"
            )

    def _on_rgb_rule_param_changed(self, source: str) -> None:
        if self._updating_ui:
            return
        rule = self._get_selected_color_rule()
        if rule is None:
            return

        self._updating_ui = True
        try:
            min_b = self._spin_rgb_min_b.value()
            max_b = self._spin_rgb_max_b.value()
            if source == "min_b" and min_b > max_b:
                max_b = min_b
                self._spin_rgb_max_b.setValue(max_b)
            elif source == "max_b" and max_b < min_b:
                min_b = max_b
                self._spin_rgb_min_b.setValue(min_b)

            min_s = self._spin_rgb_min_s.value()
            max_s = self._spin_rgb_max_s.value()
            if source == "min_s" and min_s > max_s:
                max_s = min_s
                self._spin_rgb_max_s.setValue(max_s)
            elif source == "max_s" and max_s < min_s:
                min_s = max_s
                self._spin_rgb_min_s.setValue(min_s)

            rule.rgb_tolerance = self._spin_rgb_tol.value()
            rule.rgb_min_brightness = min_b
            rule.rgb_max_brightness = max_b
            rule.rgb_min_saturation = min_s
            rule.rgb_max_saturation = max_s
        finally:
            self._updating_ui = False

        self._refresh_filtered_preview()
        self._schedule_save_config()

    def _on_hsv_rule_param_changed(self, source: str) -> None:
        if self._updating_ui:
            return
        rule = self._get_selected_color_rule()
        if rule is None:
            return

        self._updating_ui = True
        try:
            min_s = self._spin_hsv_min_s.value()
            max_s = self._spin_hsv_max_s.value()
            if source == "min_s" and min_s > max_s:
                max_s = min_s
                self._spin_hsv_max_s.setValue(max_s)
            elif source == "max_s" and max_s < min_s:
                min_s = max_s
                self._spin_hsv_min_s.setValue(min_s)

            min_v = self._spin_hsv_min_v.value()
            max_v = self._spin_hsv_max_v.value()
            if source == "min_v" and min_v > max_v:
                max_v = min_v
                self._spin_hsv_max_v.setValue(max_v)
            elif source == "max_v" and max_v < min_v:
                min_v = max_v
                self._spin_hsv_min_v.setValue(min_v)

            rule.hsv_hue_tolerance = self._spin_hsv_hue.value()
            rule.hsv_min_saturation = min_s
            rule.hsv_max_saturation = max_s
            rule.hsv_min_value = min_v
            rule.hsv_max_value = max_v
            self._update_hsv_hue_hint(rule.hsv_hue_tolerance)
        finally:
            self._updating_ui = False

        self._refresh_filtered_preview()
        self._schedule_save_config()

    def _reset_selected_color_rule(self) -> None:
        rule = self._get_selected_color_rule()
        if rule is None:
            return
        if self._config.image_filter.mode == "target_color_hsv":
            rule.reset_hsv_defaults()
            self.statusBar().showMessage(
                f"已為第 {self._selected_color_index + 1} 個顏色重新套用 HSV 智慧預設範圍"
            )
        else:
            rule.reset_rgb_defaults(self._config.image_filter.color_tolerance)
            self.statusBar().showMessage(
                f"已重設第 {self._selected_color_index + 1} 個顏色的 RGB 過濾參數"
            )
        self._sync_selected_color_editor()
        self._refresh_filtered_preview()
        self._schedule_save_config()

    def _rebuild_color_chips(self) -> None:
        """Render up to 8 shared target color chips in a compact 2x4 grid."""
        while self._color_grid.count():
            item = self._color_grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

        rules = self._config.image_filter.color_rules
        self._lbl_color_count.setText(
            f"已保留顏色 ({len(rules)} / {MAX_TARGET_COLORS})："
        )
        self._btn_add_color.setEnabled(len(rules) < MAX_TARGET_COLORS)

        if not rules:
            self._selected_color_index = 0
            empty_lbl = QLabel(
                "尚未設定保留顏色，請點擊「點原圖吸色（放大鏡）」或「＋ 新增顏色...」"
            )
            empty_lbl.setObjectName("hintLabel")
            self._color_grid.addWidget(empty_lbl, 0, 0, 1, 4)
            return

        if self._selected_color_index >= len(rules):
            self._selected_color_index = len(rules) - 1

        for idx, rule in enumerate(rules):
            r, g, b = rule.rgb
            h, s, v = rgb_to_hsv_int(r, g, b)
            is_replacing = self._eyedropper_replace_index == idx
            is_selected = self._selected_color_index == idx

            if is_replacing:
                border_color = "#f59e0b"
                border_width = "2px"
                bg_color = "#2a2415"
            elif is_selected:
                border_color = "#38bdf8"
                border_width = "2px"
                bg_color = "#172b45"
            else:
                border_color = "#334155"
                border_width = "1px"
                bg_color = "#1e293b"

            chip = QFrame()
            chip.setToolTip(
                f"RGB({r}, {g}, {b})｜HSV({h}°, {s}%, {v}%)\n"
                "點擊色票可調整此色參數；點擊左側小色塊開調色盤；右鍵更多選項"
            )
            chip.setStyleSheet(
                f"QFrame {{ background-color: {bg_color}; border: {border_width} solid "
                f"{border_color}; border-radius: 6px; }}"
            )
            chip.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            chip.customContextMenuRequested.connect(
                lambda pos, i=idx, w=chip: self._show_color_chip_menu(
                    i, w.mapToGlobal(pos)
                )
            )
            chip_row = QHBoxLayout(chip)
            chip_row.setContentsMargins(6, 3, 4, 3)
            chip_row.setSpacing(6)

            swatch_btn = QPushButton()
            swatch_btn.setFixedSize(20, 18)
            swatch_btn.setToolTip(
                f"左鍵：調色盤修改 RGB({r}, {g}, {b})｜右鍵：更多選項（含吸色取代）"
            )
            swatch_btn.setStyleSheet(
                f"background-color: rgb({r}, {g}, {b}); border: 1px solid #94a3b8; "
                "border-radius: 3px; padding: 0;"
            )
            swatch_btn.clicked.connect(
                lambda _checked=False, i=idx: self._edit_color_at(i)
            )
            swatch_btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            swatch_btn.customContextMenuRequested.connect(
                lambda pos, i=idx, w=swatch_btn: self._show_color_chip_menu(
                    i, w.mapToGlobal(pos)
                )
            )
            chip_row.addWidget(swatch_btn)

            rgb_btn = QPushButton(f"{r},{g},{b}")
            rgb_btn.setFlat(True)
            rgb_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            rgb_btn.setStyleSheet(
                "QPushButton { border: none; background: transparent; font-size: 11px; "
                "color: #e2e8f0; text-align: left; padding: 1px 0; }"
                "QPushButton:hover { color: #ffffff; }"
            )
            rgb_btn.clicked.connect(
                lambda _checked=False, i=idx: self.select_target_color(i)
            )
            rgb_btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            rgb_btn.customContextMenuRequested.connect(
                lambda pos, i=idx, w=rgb_btn: self._show_color_chip_menu(
                    i, w.mapToGlobal(pos)
                )
            )
            chip_row.addWidget(rgb_btn, stretch=1)

            del_btn = QPushButton("×")
            del_btn.setObjectName("chipDelBtn")
            del_btn.setFixedSize(20, 20)
            del_btn.setToolTip("移除此顏色")
            del_btn.clicked.connect(
                lambda _checked=False, i=idx: self._remove_color_at(i)
            )
            chip_row.addWidget(del_btn)

            row = idx // 4
            col = idx % 4
            self._color_grid.addWidget(chip, row, col)

    def _build_color_chip_menu(self, index: int) -> QMenu:
        """Create the right-click context menu for an existing target color chip."""
        menu = QMenu(self)
        act_select = menu.addAction("選取此顏色調整參數")
        act_select.triggered.connect(lambda: self.select_target_color(index))

        act_edit = menu.addAction("修改顏色（調色盤）...")
        act_edit.triggered.connect(lambda: self._edit_color_at(index))

        act_eyedrop = menu.addAction("使用吸色工具取代此顏色（放大鏡）")
        act_eyedrop.triggered.connect(
            lambda: self._start_eyedropper_replace_at(index)
        )

        menu.addSeparator()
        act_delete = menu.addAction("刪除此顏色")
        act_delete.triggered.connect(lambda: self._remove_color_at(index))
        return menu

    def _show_color_chip_menu(self, index: int, global_pos: QPoint) -> None:
        if not (0 <= index < len(self._config.image_filter.color_rules)):
            return
        menu = self._build_color_chip_menu(index)
        menu.exec(global_pos)

    def _start_eyedropper_replace_at(self, index: int) -> None:
        """Enter magnifier eyedropper mode to replace the color at `index`."""
        if not (0 <= index < len(self._config.image_filter.color_rules)):
            return
        self._eyedropper_replace_index = index
        self._selected_color_index = index
        if self._btn_eyedropper.isChecked():
            self._on_eyedropper_toggled(True)
        else:
            self._btn_eyedropper.setChecked(True)
        self._rebuild_color_chips()
        self._sync_selected_color_editor()

    def add_target_color(self, r: int, g: int, b: int) -> bool:
        """Append a shared target RGB color rule (up to MAX_TARGET_COLORS)."""
        rgb = (int(r), int(g), int(b))
        rules = self._config.image_filter.color_rules
        for existing_idx, existing in enumerate(rules):
            if existing.rgb == rgb:
                self.select_target_color(existing_idx)
                self.statusBar().showMessage(f"顏色 RGB({r}, {g}, {b}) 已存在於清單中")
                return False
        if len(rules) >= MAX_TARGET_COLORS:
            self.statusBar().showMessage(
                f"已達最多 {MAX_TARGET_COLORS} 個自訂顏色上限，請先刪除一個顏色再新增"
            )
            return False
        rules.append(
            TargetColorRule.from_rgb(
                rgb, rgb_tolerance=self._config.image_filter.color_tolerance
            )
        )
        self._selected_color_index = len(rules) - 1
        self._rebuild_color_chips()
        self._sync_selected_color_editor()
        self._refresh_filtered_preview()
        self._schedule_save_config()
        return True

    def replace_target_color(self, index: int, r: int, g: int, b: int) -> bool:
        """Replace target RGB color at `index` safely and refresh smart HSV bounds."""
        rules = self._config.image_filter.color_rules
        if not (0 <= index < len(rules)):
            return False
        new_rgb = (int(r), int(g), int(b))
        if any(i != index and rule.rgb == new_rgb for i, rule in enumerate(rules)):
            self.statusBar().showMessage(f"顏色 RGB({r}, {g}, {b}) 已存在於清單中")
            return False
        rule = rules[index]
        rule.rgb = new_rgb
        rule.reset_hsv_defaults()
        self._selected_color_index = index
        self._rebuild_color_chips()
        self._sync_selected_color_editor()
        self._refresh_filtered_preview()
        self._schedule_save_config()
        return True

    def _add_color_via_dialog(self) -> None:
        if len(self._config.image_filter.color_rules) >= MAX_TARGET_COLORS:
            return
        chosen = QColorDialog.getColor(QColor(255, 255, 255), self, "新增目標文字顏色")
        if chosen.isValid():
            self.add_target_color(chosen.red(), chosen.green(), chosen.blue())

    def _edit_color_at(self, index: int) -> None:
        rules = self._config.image_filter.color_rules
        if not (0 <= index < len(rules)):
            return
        self.select_target_color(index)
        r, g, b = rules[index].rgb
        chosen = QColorDialog.getColor(QColor(r, g, b), self, "修改目標文字顏色")
        if chosen.isValid():
            self.replace_target_color(
                index, chosen.red(), chosen.green(), chosen.blue()
            )

    def _remove_color_at(self, index: int) -> None:
        rules = self._config.image_filter.color_rules
        if 0 <= index < len(rules):
            rules.pop(index)
            if self._eyedropper_replace_index is not None:
                if self._eyedropper_replace_index == index:
                    self._eyedropper_replace_index = None
                    if self._btn_eyedropper.isChecked():
                        self._btn_eyedropper.setChecked(False)
                elif self._eyedropper_replace_index > index:
                    self._eyedropper_replace_index -= 1
            if not rules:
                self._selected_color_index = 0
            elif self._selected_color_index >= len(rules):
                self._selected_color_index = len(rules) - 1
            elif self._selected_color_index > index:
                self._selected_color_index -= 1
            self._rebuild_color_chips()
            self._sync_selected_color_editor()
            self._refresh_filtered_preview()
            self._schedule_save_config()

    def _clear_target_colors(self) -> None:
        self._config.image_filter.color_rules.clear()
        self._selected_color_index = 0
        self._eyedropper_replace_index = None
        if self._btn_eyedropper.isChecked():
            self._btn_eyedropper.setChecked(False)
        self._rebuild_color_chips()
        self._sync_selected_color_editor()
        self._refresh_filtered_preview()
        self._schedule_save_config()
        self.statusBar().showMessage("已清空自訂保留顏色")

    def _on_eyedropper_toggled(self, checked: bool) -> None:
        if checked and self._config.preview_layout == "processed_only":
            # Ensure original screenshot is visible so the user can pick from it
            self._set_preview_layout_tab("raw_only")
        self._preview_raw.set_eyedropper_enabled(checked)
        if checked:
            if self._eyedropper_replace_index is not None:
                slot_no = self._eyedropper_replace_index + 1
                self._lbl_raw_title.setText(
                    f"原始截圖（正在取代第 {slot_no} 個顏色：對準字線左鍵點擊，右鍵或 Esc 取消）"
                )
                self.statusBar().showMessage(
                    f"吸色取代模式：請點擊原始截圖上的像素以取代第 {slot_no} 個顏色"
                )
            else:
                self._lbl_raw_title.setText(
                    "原始截圖（移動滑鼠放大鏡對準字線，左鍵連續吸色，右鍵或 Esc 結束）"
                )
                self.statusBar().showMessage(
                    "吸色放大鏡已開啟：移至原始截圖左鍵可連續加入最多 8 色，右鍵或 Esc 退出"
                )
        else:
            had_replace = self._eyedropper_replace_index is not None
            self._eyedropper_replace_index = None
            if had_replace:
                self._rebuild_color_chips()
            self._lbl_raw_title.setText("原始截圖")

    def _on_color_picked_from_preview(self, r: int, g: int, b: int) -> None:
        if self._eyedropper_replace_index is not None:
            idx = self._eyedropper_replace_index
            self._eyedropper_replace_index = None
            replaced = self.replace_target_color(idx, r, g, b)
            self._btn_eyedropper.setChecked(False)
            if replaced:
                self.statusBar().showMessage(
                    f"已使用吸色工具將第 {idx + 1} 個顏色更新為 RGB({r}, {g}, {b})"
                )
            return

        added = self.add_target_color(r, g, b)
        count = len(self._config.image_filter.target_colors)
        if added:
            self.statusBar().showMessage(
                f"已吸取並加入 RGB({r}, {g}, {b})（目前 {count} / {MAX_TARGET_COLORS} 色）"
            )
        if count >= MAX_TARGET_COLORS:
            self._btn_eyedropper.setChecked(False)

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
        self._set_captured_image(cropped, run_ocr=True, speak_after=True)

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

        self._set_captured_image(img, run_ocr=True, speak_after=True)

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
        self, image: Image.Image, run_ocr: bool, speak_after: bool
    ) -> None:
        self._raw_image = image
        self._processed_image = process_image(image, self._config.image_filter)
        if run_ocr and self._processed_image is not None:
            # Launch OCR + TTS immediately before QPixmap conversion/scaling on GUI thread
            self._submit_ocr_pipeline(self._processed_image, speak_after=speak_after)
            raw_ref = self._raw_image
            proc_ref = self._processed_image
            QTimer.singleShot(
                0, lambda: self._render_captured_previews(raw_ref, proc_ref)
            )
        else:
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
        self._txt_ocr_result.setPlainText(result.text)
        if result.text.strip():
            self.statusBar().showMessage(
                f"OCR 辨識完成（{len(result.text)} 字，語系：{result.language or '自動'}）"
            )
        else:
            self.statusBar().showMessage("OCR 完成，但未辨識到任何文字（可嘗試微調影像濾鏡）")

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
