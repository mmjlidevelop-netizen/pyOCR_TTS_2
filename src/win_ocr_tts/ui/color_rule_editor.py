"""Modeless multi-open editor window for a single ColorFilterRule (RGB or HSV)."""

from __future__ import annotations

from contextlib import AbstractContextManager, nullcontext
from typing import Callable

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QColor, QKeyEvent, QPixmap
from PySide6.QtWidgets import (
    QColorDialog,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..config import (
    ColorFilterRule,
    parse_hex_rgb,
    rgb_chroma_int,
    rgb_luma_int,
    rgb_to_hsv_int,
)
from ..image_processing import (
    PrecomputedImageArrays,
    apply_rule_to_precomputed,
    load_color_filter_test_preview,
)
from .overlay import pil_to_qpixmap
from .scrub_spinbox import ScrubLabel, ScrubSpinBox


class ColorRuleEditorWindow(QDialog):
    """Independent modeless dialog for editing one ColorFilterRule's color and parameters."""

    MINI_PREVIEW_W = 368
    MINI_PREVIEW_H = 207
    PREVIEW_SRC_W = 960
    PREVIEW_SRC_H = 540

    rule_changed = Signal(str, bool)
    rule_scrub_finished = Signal(str)
    eyedropper_requested = Signal(str)
    window_closed = Signal(str)

    def __init__(
        self,
        rule: ColorFilterRule,
        parent: QWidget | None = None,
        hotkey_suspender: Callable[[], AbstractContextManager[None]] | None = None,
    ) -> None:
        super().__init__(parent, Qt.WindowType.Window)
        self._rule = rule
        self._hotkey_suspender = hotkey_suspender
        self._updating_ui = False
        self._is_scrubbing = False
        self._show_before = False
        self._precomputed: PrecomputedImageArrays | None = (
            load_color_filter_test_preview(self.PREVIEW_SRC_W, self.PREVIEW_SRC_H)
        )
        self._before_pixmap: QPixmap | None = (
            pil_to_qpixmap(self._precomputed.pil_image)
            if self._precomputed is not None
            else None
        )
        self._current_pixmap: QPixmap | None = None

        self._mini_preview_timer = QTimer(self)
        self._mini_preview_timer.setSingleShot(True)
        self._mini_preview_timer.setInterval(16)
        self._mini_preview_timer.timeout.connect(self._refresh_mini_preview)

        self.setModal(False)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setMinimumWidth(470)
        self.resize(480, 515)

        self._build_ui()
        self.sync_from_rule(rule)

    @property
    def rule_id(self) -> str:
        return self._rule.id

    def _make_scrub_label(
        self,
        text: str,
        target: ScrubSpinBox,
        *,
        on_double_click: Callable[[], None] | None = None,
    ) -> ScrubLabel:
        lbl = ScrubLabel(text, target, on_double_click=on_double_click)
        lbl.scrub_started.connect(self._on_scrub_started)
        lbl.scrub_finished.connect(self._on_scrub_finished)
        return lbl

    def _on_scrub_started(self) -> None:
        self._is_scrubbing = True

    def _on_scrub_finished(self) -> None:
        self._is_scrubbing = False
        self._mini_preview_timer.stop()
        self._refresh_mini_preview()
        self.rule_scrub_finished.emit(self._rule.id)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        # 1. Color Picker + Hex + Eyedropper + Enable Row
        color_row = QHBoxLayout()
        color_row.setSpacing(8)

        self._btn_swatch = QPushButton()
        self._btn_swatch.setFixedSize(30, 30)
        self._btn_swatch.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_swatch.setToolTip("點擊開啟調色盤選擇顏色")
        self._btn_swatch.clicked.connect(self._pick_color_dialog)
        color_row.addWidget(self._btn_swatch)

        self._edit_hex = QLineEdit()
        self._edit_hex.setFixedWidth(92)
        self._edit_hex.setMaxLength(7)
        self._edit_hex.setPlaceholderText("#FFFFFF")
        self._edit_hex.setToolTip("輸入 RGB 十六進制色碼（例如 #FFF01E）後按 Enter")
        self._edit_hex.editingFinished.connect(self._on_hex_committed)
        color_row.addWidget(self._edit_hex)

        self._btn_eyedropper = QPushButton("從原圖吸色")
        self._btn_eyedropper.setToolTip("切換至主視窗原圖放大鏡吸色取代此顏色")
        self._btn_eyedropper.clicked.connect(
            lambda: self.eyedropper_requested.emit(self._rule.id)
        )
        color_row.addWidget(self._btn_eyedropper)

        color_row.addStretch(1)

        self._chk_enabled = QPushButton()
        self._chk_enabled.setCheckable(True)
        self._chk_enabled.setCursor(Qt.CursorShape.PointingHandCursor)
        self._chk_enabled.setMinimumWidth(86)
        self._chk_enabled.setToolTip("點擊切換此顏色的啟用（綠）／停用（黃）狀態")
        self._chk_enabled.toggled.connect(self._on_enabled_toggled)
        color_row.addWidget(self._chk_enabled)
        root.addLayout(color_row)

        # 2. Mini Live Preview of color_filter_test.webp
        preview_card = QFrame()
        preview_card.setObjectName("colorParamCard")
        pv_layout = QVBoxLayout(preview_card)
        pv_layout.setContentsMargins(8, 6, 8, 8)
        pv_layout.setSpacing(6)

        pv_header = QHBoxLayout()
        self._lbl_preview_title = QLabel("測試圖預覽（AFTER 濾鏡結果）")
        self._lbl_preview_title.setStyleSheet(
            "border: none; background: transparent; color: #cbd5e1; font-size: 12px;"
        )
        pv_header.addWidget(self._lbl_preview_title, stretch=1)

        self._btn_toggle_before = QPushButton("切換原圖 (Alt)")
        self._btn_toggle_before.setCheckable(True)
        self._btn_toggle_before.setStyleSheet("padding: 2px 8px; font-size: 11px;")
        self._btn_toggle_before.toggled.connect(self._on_toggle_before_after)
        pv_header.addWidget(self._btn_toggle_before)
        pv_layout.addLayout(pv_header)

        self._lbl_mini_preview = QLabel()
        self._lbl_mini_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_mini_preview.setMinimumSize(self.MINI_PREVIEW_W, self.MINI_PREVIEW_H)
        self._lbl_mini_preview.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored
        )
        self._lbl_mini_preview.setStyleSheet(
            "border: 1px solid #334155; border-radius: 4px; background-color: #0b1220;"
        )
        self._lbl_mini_preview.installEventFilter(self)
        pv_layout.addWidget(self._lbl_mini_preview, stretch=1)
        root.addWidget(preview_card, stretch=1)

        # 3. Per-Color Mode Switcher (RGB vs HSV)
        mode_row = QHBoxLayout()
        mode_row.setSpacing(6)
        mode_lbl = QLabel("此色過濾模式：")
        mode_row.addWidget(mode_lbl)

        self._btn_mode_rgb = QPushButton("RGB 過濾")
        self._btn_mode_rgb.setCheckable(True)
        self._btn_mode_rgb.clicked.connect(lambda: self._set_rule_mode("rgb"))
        mode_row.addWidget(self._btn_mode_rgb)

        self._btn_mode_hsv = QPushButton("HSV 過濾")
        self._btn_mode_hsv.setCheckable(True)
        self._btn_mode_hsv.clicked.connect(lambda: self._set_rule_mode("hsv"))
        mode_row.addWidget(self._btn_mode_hsv)

        mode_row.addStretch(1)

        self._btn_reset = QPushButton("重設預設值")
        self._btn_reset.setStyleSheet("padding: 4px 10px; font-size: 11px;")
        self._btn_reset.clicked.connect(self._on_reset_clicked)
        mode_row.addWidget(self._btn_reset)
        root.addLayout(mode_row)

        # 4. Per-Mode Parameter Stack (ScrubSpinBox + ScrubLabel)
        param_card = QFrame()
        param_card.setObjectName("colorParamCard")
        pc_layout = QVBoxLayout(param_card)
        pc_layout.setContentsMargins(10, 8, 10, 10)
        pc_layout.setSpacing(6)

        self._lbl_color_metrics = QLabel()
        self._lbl_color_metrics.setStyleSheet(
            "border: none; background: transparent; color: #94a3b8; font-size: 11px;"
        )
        pc_layout.addWidget(self._lbl_color_metrics)

        self._param_stack = QStackedWidget()
        self._param_stack.setStyleSheet("background: transparent;")

        # Page 0: RGB
        rgb_page = QWidget()
        rgb_layout = QVBoxLayout(rgb_page)
        rgb_layout.setContentsMargins(0, 2, 0, 0)
        rgb_layout.setSpacing(8)

        self._spin_rgb_tol = ScrubSpinBox(0, 255, 45, fast_step=10)
        self._spin_rgb_min_b = ScrubSpinBox(0, 255, 0, fast_step=10)
        self._spin_rgb_max_b = ScrubSpinBox(0, 255, 255, fast_step=10)
        self._spin_rgb_min_s = ScrubSpinBox(0, 255, 0, fast_step=10)
        self._spin_rgb_max_s = ScrubSpinBox(0, 255, 255, fast_step=10)

        self._spin_rgb_tol.valueChanged.connect(lambda _v: self._on_rgb_changed("tol"))
        self._spin_rgb_min_b.valueChanged.connect(
            lambda _v: self._on_rgb_changed("min_b")
        )
        self._spin_rgb_max_b.valueChanged.connect(
            lambda _v: self._on_rgb_changed("max_b")
        )
        self._spin_rgb_min_s.valueChanged.connect(
            lambda _v: self._on_rgb_changed("min_s")
        )
        self._spin_rgb_max_s.valueChanged.connect(
            lambda _v: self._on_rgb_changed("max_s")
        )

        r_tol_row = QHBoxLayout()
        r_tol_row.setSpacing(6)
        r_tol_row.addWidget(
            self._make_scrub_label(
                "色彩容差",
                self._spin_rgb_tol,
                on_double_click=lambda: self._spin_rgb_tol.setValue(45),
            )
        )
        r_tol_row.addWidget(self._spin_rgb_tol)
        r_tol_hint = QLabel("RGB 歐氏距離（滾輪 / Shift×10 / 拖曳標籤微調）")
        r_tol_hint.setStyleSheet(
            "border: none; background: transparent; color: #94a3b8; font-size: 11px;"
        )
        r_tol_row.addWidget(r_tol_hint, stretch=1)
        rgb_layout.addLayout(r_tol_row)

        r_b_row = QHBoxLayout()
        r_b_row.setSpacing(6)
        r_b_row.addWidget(
            self._make_scrub_label(
                "亮度最小",
                self._spin_rgb_min_b,
                on_double_click=lambda: self._spin_rgb_min_b.setValue(0),
            )
        )
        r_b_row.addWidget(self._spin_rgb_min_b)
        r_b_tilde = QLabel("~")
        r_b_tilde.setStyleSheet("border: none; background: transparent; color: #94a3b8;")
        r_b_row.addWidget(r_b_tilde)
        r_b_row.addWidget(
            self._make_scrub_label(
                "最大",
                self._spin_rgb_max_b,
                on_double_click=lambda: self._spin_rgb_max_b.setValue(255),
            )
        )
        r_b_row.addWidget(self._spin_rgb_max_b)
        r_b_hint = QLabel("感知亮度區間（過濾暗處 ~ 過濾亮處）")
        r_b_hint.setStyleSheet(
            "border: none; background: transparent; color: #94a3b8; font-size: 11px;"
        )
        r_b_row.addWidget(r_b_hint, stretch=1)
        rgb_layout.addLayout(r_b_row)

        r_s_row = QHBoxLayout()
        r_s_row.setSpacing(6)
        r_s_row.addWidget(
            self._make_scrub_label(
                "彩度最小",
                self._spin_rgb_min_s,
                on_double_click=lambda: self._spin_rgb_min_s.setValue(0),
            )
        )
        r_s_row.addWidget(self._spin_rgb_min_s)
        r_s_tilde = QLabel("~")
        r_s_tilde.setStyleSheet("border: none; background: transparent; color: #94a3b8;")
        r_s_row.addWidget(r_s_tilde)
        r_s_row.addWidget(
            self._make_scrub_label(
                "最大",
                self._spin_rgb_max_s,
                on_double_click=lambda: self._spin_rgb_max_s.setValue(255),
            )
        )
        r_s_row.addWidget(self._spin_rgb_max_s)
        r_s_hint = QLabel("RGB 彩度區間（濾灰白 ~ 低彩度過濾）")
        r_s_hint.setStyleSheet(
            "border: none; background: transparent; color: #94a3b8; font-size: 11px;"
        )
        r_s_row.addWidget(r_s_hint, stretch=1)
        rgb_layout.addLayout(r_s_row)
        self._param_stack.addWidget(rgb_page)

        # Page 1: HSV
        hsv_page = QWidget()
        hsv_layout = QVBoxLayout(hsv_page)
        hsv_layout.setContentsMargins(0, 2, 0, 0)
        hsv_layout.setSpacing(8)

        self._spin_hsv_hue = ScrubSpinBox(0, 180, 18, suffix="°", fast_step=10)
        self._spin_hsv_min_s = ScrubSpinBox(0, 100, 0, suffix="%", fast_step=5)
        self._spin_hsv_max_s = ScrubSpinBox(0, 100, 100, suffix="%", fast_step=5)
        self._spin_hsv_min_v = ScrubSpinBox(0, 100, 0, suffix="%", fast_step=5)
        self._spin_hsv_max_v = ScrubSpinBox(0, 100, 100, suffix="%", fast_step=5)

        self._spin_hsv_hue.valueChanged.connect(lambda _v: self._on_hsv_changed("hue"))
        self._spin_hsv_min_s.valueChanged.connect(
            lambda _v: self._on_hsv_changed("min_s")
        )
        self._spin_hsv_max_s.valueChanged.connect(
            lambda _v: self._on_hsv_changed("max_s")
        )
        self._spin_hsv_min_v.valueChanged.connect(
            lambda _v: self._on_hsv_changed("min_v")
        )
        self._spin_hsv_max_v.valueChanged.connect(
            lambda _v: self._on_hsv_changed("max_v")
        )

        h_row = QHBoxLayout()
        h_row.setSpacing(6)
        h_row.addWidget(
            self._make_scrub_label(
                "色相容差 ±",
                self._spin_hsv_hue,
                on_double_click=self._on_reset_clicked,
            )
        )
        h_row.addWidget(self._spin_hsv_hue)
        self._lbl_hsv_hue_hint = QLabel()
        self._lbl_hsv_hue_hint.setStyleSheet(
            "border: none; background: transparent; color: #94a3b8; font-size: 11px;"
        )
        h_row.addWidget(self._lbl_hsv_hue_hint, stretch=1)
        hsv_layout.addLayout(h_row)

        hs_row = QHBoxLayout()
        hs_row.setSpacing(6)
        hs_row.addWidget(
            self._make_scrub_label(
                "飽和最小",
                self._spin_hsv_min_s,
                on_double_click=lambda: self._spin_hsv_min_s.setValue(0),
            )
        )
        hs_row.addWidget(self._spin_hsv_min_s)
        hs_tilde = QLabel("~")
        hs_tilde.setStyleSheet("border: none; background: transparent; color: #94a3b8;")
        hs_row.addWidget(hs_tilde)
        hs_row.addWidget(
            self._make_scrub_label(
                "最大",
                self._spin_hsv_max_s,
                on_double_click=lambda: self._spin_hsv_max_s.setValue(100),
            )
        )
        hs_row.addWidget(self._spin_hsv_max_s)
        hs_hint = QLabel("HSV 飽和度區間（0% ~ 100%）")
        hs_hint.setStyleSheet(
            "border: none; background: transparent; color: #94a3b8; font-size: 11px;"
        )
        hs_row.addWidget(hs_hint, stretch=1)
        hsv_layout.addLayout(hs_row)

        hv_row = QHBoxLayout()
        hv_row.setSpacing(6)
        hv_row.addWidget(
            self._make_scrub_label(
                "明度最小",
                self._spin_hsv_min_v,
                on_double_click=lambda: self._spin_hsv_min_v.setValue(0),
            )
        )
        hv_row.addWidget(self._spin_hsv_min_v)
        hv_tilde = QLabel("~")
        hv_tilde.setStyleSheet("border: none; background: transparent; color: #94a3b8;")
        hv_row.addWidget(hv_tilde)
        hv_row.addWidget(
            self._make_scrub_label(
                "最大",
                self._spin_hsv_max_v,
                on_double_click=lambda: self._spin_hsv_max_v.setValue(100),
            )
        )
        hv_row.addWidget(self._spin_hsv_max_v)
        hv_hint = QLabel("HSV 明度區間（0% ~ 100%）")
        hv_hint.setStyleSheet(
            "border: none; background: transparent; color: #94a3b8; font-size: 11px;"
        )
        hv_row.addWidget(hv_hint, stretch=1)
        hsv_layout.addLayout(hv_row)
        self._param_stack.addWidget(hsv_page)

        pc_layout.addWidget(self._param_stack)
        root.addWidget(param_card)

    def sync_from_rule(self, rule: ColorFilterRule) -> None:
        """Refresh all controls from the given rule without emitting rule_changed."""
        self._rule = rule
        prev = self._updating_ui
        self._updating_ui = True
        try:
            r, g, b = rule.rgb
            hex_code = rule.hex_code
            self.setWindowTitle(f"編輯顏色 {hex_code} ({rule.mode.upper()})")
            self._btn_swatch.setStyleSheet(
                f"background-color: rgb({r}, {g}, {b}); "
                "border: 2px solid #94a3b8; border-radius: 15px; padding: 0;"
            )
            self._edit_hex.setText(hex_code)
            self._chk_enabled.setChecked(rule.enabled)
            self._apply_enabled_button_style(rule.enabled)

            is_hsv = rule.mode == "hsv"
            self._btn_mode_rgb.setChecked(not is_hsv)
            self._btn_mode_hsv.setChecked(is_hsv)
            self._param_stack.setCurrentIndex(1 if is_hsv else 0)
            self._btn_reset.setText("智慧重設 HSV" if is_hsv else "重設 RGB")

            luma = rgb_luma_int(r, g, b)
            chroma = rgb_chroma_int(r, g, b)
            h, s, v = rgb_to_hsv_int(r, g, b)
            self._lbl_color_metrics.setText(
                f"目標色：RGB({r}, {g}, {b})｜亮度 {luma}｜彩度 {chroma}｜H {h}° / S {s}% / V {v}%"
            )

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
            self._update_hsv_hint(rule.hsv_hue_tolerance)
        finally:
            self._updating_ui = prev
        self._refresh_mini_preview()

    def _update_hsv_hint(self, hue_tol: int) -> None:
        if hue_tol >= 180:
            self._lbl_hsv_hue_hint.setText("不限色相（純由飽和度＋明度篩選，適用黑白灰）")
        else:
            self._lbl_hsv_hue_hint.setText(f"環狀比對 H ± {hue_tol}°（180° = 不限色相）")

    def _update_preview_pixmap_scale(self) -> None:
        if self._current_pixmap is None or self._current_pixmap.isNull():
            return
        rect = self._lbl_mini_preview.contentsRect()
        target_w = max(1, rect.width() - 2)
        target_h = max(1, rect.height() - 2)
        scaled = self._current_pixmap.scaled(
            target_w,
            target_h,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self._lbl_mini_preview.setPixmap(scaled)

    def _refresh_mini_preview(self) -> None:
        if self._precomputed is None:
            self._current_pixmap = None
            self._lbl_mini_preview.setText("找不到測試圖 color_filter_test.webp")
            return
        if self._show_before:
            self._current_pixmap = self._before_pixmap
            self._lbl_preview_title.setText("測試圖預覽（BEFORE 原圖）")
        else:
            filtered = apply_rule_to_precomputed(self._precomputed, self._rule)
            self._current_pixmap = pil_to_qpixmap(filtered)
            self._lbl_preview_title.setText(
                f"測試圖預覽（AFTER · {self._rule.mode.upper()} 單色結果）"
            )
        self._update_preview_pixmap_scale()

    def _on_toggle_before_after(self, checked: bool) -> None:
        self._show_before = checked
        self._btn_toggle_before.setText("顯示濾鏡 (Alt)" if checked else "切換原圖 (Alt)")
        self._refresh_mini_preview()

    def _pick_color_dialog(self) -> None:
        r, g, b = self._rule.rgb
        cm = (
            self._hotkey_suspender()
            if self._hotkey_suspender is not None
            else nullcontext()
        )
        with cm:
            chosen = QColorDialog.getColor(QColor(r, g, b), self, "選擇目標文字顏色")
        if chosen.isValid():
            self._apply_new_rgb((chosen.red(), chosen.green(), chosen.blue()))

    def _on_hex_committed(self) -> None:
        if self._updating_ui:
            return
        parsed = parse_hex_rgb(self._edit_hex.text())
        if parsed is None:
            self._edit_hex.setText(self._rule.hex_code)
            return
        if parsed != self._rule.rgb:
            self._apply_new_rgb(parsed)
        else:
            self._edit_hex.setText(self._rule.hex_code)

    def _apply_new_rgb(self, new_rgb: tuple[int, int, int]) -> None:
        self._rule.rgb = new_rgb
        self._rule.reset_hsv_defaults()
        self.sync_from_rule(self._rule)
        self.rule_changed.emit(self._rule.id, False)

    def _apply_enabled_button_style(self, enabled: bool) -> None:
        if enabled:
            self._chk_enabled.setText("● 已啟用")
            self._chk_enabled.setStyleSheet(
                "QPushButton { background-color: #166534; border: 1px solid #22c55e; "
                "border-radius: 6px; padding: 5px 10px; color: #dcfce7; font-weight: 700; }"
                "QPushButton:hover { background-color: #15803d; border-color: #4ade80; }"
            )
        else:
            self._chk_enabled.setText("○ 已停用")
            self._chk_enabled.setStyleSheet(
                "QPushButton { background-color: #854d0e; border: 1px solid #facc15; "
                "border-radius: 6px; padding: 5px 10px; color: #fef08a; font-weight: 700; }"
                "QPushButton:hover { background-color: #a16207; border-color: #fde047; }"
            )

    def _on_enabled_toggled(self, checked: bool) -> None:
        self._apply_enabled_button_style(bool(checked))
        if self._updating_ui:
            return
        self._rule.enabled = bool(checked)
        self.rule_changed.emit(self._rule.id, False)

    def _set_rule_mode(self, mode: str) -> None:
        if self._updating_ui:
            return
        clean_mode = "hsv" if mode == "hsv" else "rgb"
        if self._rule.mode == clean_mode:
            self.sync_from_rule(self._rule)
            return
        self._rule.mode = clean_mode
        self.sync_from_rule(self._rule)
        self.rule_changed.emit(self._rule.id, False)

    def _schedule_mini_preview(self) -> None:
        if self._is_scrubbing:
            if not self._mini_preview_timer.isActive():
                self._mini_preview_timer.start()
        else:
            self._mini_preview_timer.stop()
            self._refresh_mini_preview()

    def _on_rgb_changed(self, source: str) -> None:
        if self._updating_ui:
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

            self._rule.rgb_tolerance = self._spin_rgb_tol.value()
            self._rule.rgb_min_brightness = min_b
            self._rule.rgb_max_brightness = max_b
            self._rule.rgb_min_saturation = min_s
            self._rule.rgb_max_saturation = max_s
        finally:
            self._updating_ui = False

        self._schedule_mini_preview()
        self.rule_changed.emit(self._rule.id, self._is_scrubbing)

    def _on_hsv_changed(self, source: str) -> None:
        if self._updating_ui:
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

            self._rule.hsv_hue_tolerance = self._spin_hsv_hue.value()
            self._rule.hsv_min_saturation = min_s
            self._rule.hsv_max_saturation = max_s
            self._rule.hsv_min_value = min_v
            self._rule.hsv_max_value = max_v
            self._update_hsv_hint(self._rule.hsv_hue_tolerance)
        finally:
            self._updating_ui = False

        self._schedule_mini_preview()
        self.rule_changed.emit(self._rule.id, self._is_scrubbing)

    def _on_reset_clicked(self) -> None:
        if self._rule.mode == "hsv":
            self._rule.reset_hsv_defaults()
        else:
            self._rule.reset_rgb_defaults()
        self.sync_from_rule(self._rule)
        self.rule_changed.emit(self._rule.id, False)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self._lbl_mini_preview and event.type() == QEvent.Type.Resize:
            self._update_preview_pixmap_scale()
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Alt and not event.isAutoRepeat():
            self._btn_toggle_before.toggle()
            event.accept()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event: QCloseEvent) -> None:
        self._mini_preview_timer.stop()
        if self._is_scrubbing:
            self._is_scrubbing = False
            self.rule_scrub_finished.emit(self._rule.id)
        self.window_closed.emit(self._rule.id)
        super().closeEvent(event)
