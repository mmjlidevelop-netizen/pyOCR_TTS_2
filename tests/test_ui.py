"""Headless PySide6 UI tests (runs with QT_QPA_PLATFORM=offscreen)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QWheelEvent
from PySide6.QtWidgets import QApplication

from tests.test_edge_tts import (
    make_mock_edge_playback_modules,
    make_mock_edge_tts_module,
)
from tests.test_ocr_tts import _make_mock_ocr_modules, _make_mock_tts_modules
from win_ocr_tts.config import (
    DEFAULT_EDGE_VOICE_ID,
    MAX_TARGET_COLORS,
    AppConfig,
    CaptureRegion,
    load_config,
)
from win_ocr_tts.hotkeys import GlobalHotkeyManager
from win_ocr_tts.ui.main_window import MainWindow
from win_ocr_tts.ui.tray import TrayController, create_app_icon
from win_ocr_tts.worker import WinRTWorker


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


def test_main_window_filters_multicolor_loupe_tabs_ctrl_tab_tray_pause_and_quit(
    qapp: QApplication, tmp_path: Path
) -> None:
    tts_records: dict[str, Any] = {}
    worker = WinRTWorker(
        ocr_modules=_make_mock_ocr_modules(["白 字 測 試"]),
        tts_modules=_make_mock_tts_modules(tts_records),
    )
    worker.start()

    cfg_path = tmp_path / "config.json"
    cfg = AppConfig()
    hotkey_mgr = GlobalHotkeyManager(qapp)
    tray = TrayController(create_app_icon(), qapp)
    win = MainWindow(
        config=cfg,
        worker=worker,
        hotkey_manager=hotkey_mgr,
        tray=tray,
        config_path=cfg_path,
    )

    try:
        # 0. Verify built-in color filter test image is loaded by default without triggering OCR/TTS
        assert win._raw_image is not None
        assert win._processed_image is not None
        assert win._raw_image.size == win._processed_image.size
        assert win._preview_raw._pixmap is not None
        assert win._preview_processed._pixmap is not None
        assert not tts_records

        # 1. Verify strictly the 5 filter modes exist
        modes = [
            win._combo_filter_mode.itemData(i)
            for i in range(win._combo_filter_mode.count())
        ]
        assert modes == [
            "white_text",
            "black_text",
            "target_color",
            "target_color_hsv",
            "none",
        ]

        # Switch to black_text mode and verify sliders update config
        win._combo_filter_mode.setCurrentIndex(
            win._combo_filter_mode.findData("black_text")
        )
        assert cfg.image_filter.mode == "black_text"
        assert win._filter_stack.currentIndex() == 1
        win._slider_black_brightness.setValue(65)
        win._slider_black_sat.setValue(30)
        assert cfg.image_filter.black_max_brightness == 65
        assert cfg.image_filter.black_max_saturation == 30
        assert win._lbl_black_brightness.text() == "65"
        assert win._lbl_black_sat.text() == "30"
        win._combo_filter_mode.setCurrentIndex(
            win._combo_filter_mode.findData("white_text")
        )

        # 2. Verify top-right red Quit button exists and is styled with quitBtn id
        assert win._btn_quit_app.text() == "關閉"
        assert win._btn_quit_app.objectName() == "quitBtn"

        # 3. Verify TTS sliders update config
        win._slider_rate.setValue(150)
        win._slider_pitch.setValue(120)
        win._slider_volume.setValue(80)
        assert cfg.tts.rate == pytest.approx(1.5)
        assert cfg.tts.pitch == pytest.approx(1.2)
        assert cfg.tts.volume == pytest.approx(0.8)

        # 4. Verify browser-style preview tabs & Ctrl+Tab toggle between single views
        tab_modes = [
            win._preview_tab_bar.tabData(i)
            for i in range(win._preview_tab_bar.count())
        ]
        assert tab_modes == ["vertical", "horizontal", "raw_only", "processed_only"]

        win.show()
        qapp.processEvents()

        win._set_preview_layout_tab("horizontal")
        assert win._preview_splitter.orientation() == Qt.Orientation.Horizontal
        assert win._raw_container.isVisible()
        assert win._proc_container.isVisible()

        # Ctrl+Tab should NOT alter dual-view layout
        ctrl_tab = QKeyEvent(
            QEvent.Type.KeyPress, Qt.Key.Key_Tab, Qt.KeyboardModifier.ControlModifier
        )
        win.keyPressEvent(ctrl_tab)
        assert cfg.preview_layout == "horizontal"

        # Switch to raw_only -> Ctrl+Tab toggles to processed_only -> Ctrl+Tab back to raw_only
        win._set_preview_layout_tab("raw_only")
        assert win._raw_container.isVisible()
        assert not win._proc_container.isVisible()

        win.keyPressEvent(
            QKeyEvent(
                QEvent.Type.KeyPress,
                Qt.Key.Key_Tab,
                Qt.KeyboardModifier.ControlModifier,
            )
        )
        assert cfg.preview_layout == "processed_only"
        assert not win._raw_container.isVisible()
        assert win._proc_container.isVisible()

        win.keyPressEvent(
            QKeyEvent(
                QEvent.Type.KeyPress,
                Qt.Key.Key_Tab,
                Qt.KeyboardModifier.ControlModifier,
            )
        )
        assert cfg.preview_layout == "raw_only"
        assert win._raw_container.isVisible()
        assert not win._proc_container.isVisible()

        win._set_preview_layout_tab("vertical")
        assert win._preview_splitter.orientation() == Qt.Orientation.Vertical
        assert win._raw_container.isVisible()
        assert win._proc_container.isVisible()

        # 5. Verify right panel stays compact on expand by default, yet allows resizing up to ~40% width
        win.resize(1120, 720)
        qapp.processEvents()
        left_w_small = win._left_panel.width()
        right_w_small = win._right_tabs.width()
        assert win._right_tabs.maximumWidth() == int(1120 * 0.40)

        win.resize(1920, 1080)
        qapp.processEvents()
        left_w_large = win._left_panel.width()
        right_w_large = win._right_tabs.width()
        max_40_pct = int(1920 * 0.40)

        assert left_w_large > left_w_small + 600
        assert win._right_tabs.maximumWidth() == max_40_pct
        assert abs(right_w_large - right_w_small) <= 40

        # User drags splitter wider -> right panel expands up to 40% cap
        win._main_splitter.setSizes([900, 1000])
        qapp.processEvents()
        assert win._right_tabs.width() > 600
        assert win._right_tabs.width() <= max_40_pct

        # 6. Simulate default region selection & persistence
        arr = np.full((20, 40, 3), 30, dtype=np.uint8)
        arr[5:15, 10:30] = (255, 255, 255)
        sample_img = Image.fromarray(arr, mode="RGB")
        region = CaptureRegion(left=120, top=240, width=400, height=100)
        win._on_default_region_selected(region, sample_img)
        assert cfg.default_region == region
        assert "400 × 100" in win._lbl_default_region.text()

        # 7. Switch to target_color mode, test right-click chip menu & eyedropper replace
        win._combo_filter_mode.setCurrentIndex(
            win._combo_filter_mode.findData("target_color")
        )
        menu = win._build_color_chip_menu(0)
        action_texts = [a.text() for a in menu.actions() if not a.isSeparator()]
        assert any("修改顏色" in t for t in action_texts)
        assert any("吸色" in t for t in action_texts)

        # Trigger "replace slot 0 via eyedropper" and pick a new RGB color
        win._start_eyedropper_replace_at(0)
        assert win._eyedropper_replace_index == 0
        assert win._btn_eyedropper.isChecked()
        win._preview_raw._loupe.update_sample(sample_img, 15, 10, QPoint(200, 200))
        assert win._preview_raw._loupe._center_rgb == (255, 255, 255)

        win._on_color_picked_from_preview(250, 210, 40)
        assert win._config.image_filter.target_colors == [(250, 210, 40)]
        assert win._eyedropper_replace_index is None
        assert not win._btn_eyedropper.isChecked()

        # Add 7 more colors -> reaches cap of 8
        for i in range(1, 8):
            assert win.add_target_color(i * 30, 100, 200) is True
        assert len(win._config.image_filter.target_colors) == MAX_TARGET_COLORS
        assert win.add_target_color(10, 20, 30) is False

        # 7b. Verify shared color list & per-color RGB/HSV ScrubSpinBox independence
        win.select_target_color(0)
        assert win._color_param_stack.currentIndex() == 0
        win._spin_rgb_tol.setValue(72)
        win._spin_rgb_min_b.setValue(180)
        win._spin_rgb_max_b.setValue(120)  # lowering max below min pulls min down
        assert win._spin_rgb_min_b.value() == 120
        assert win._config.image_filter.color_rules[0].rgb_tolerance == 72
        assert win._config.image_filter.color_rules[0].rgb_min_brightness == 120
        assert win._config.image_filter.color_rules[0].rgb_max_brightness == 120
        # Color 1 remains untouched
        assert win._config.image_filter.color_rules[1].rgb_tolerance == 45

        # Switch to HSV mode: exact same 8 colors are shared, sub-stack switches to HSV
        win._combo_filter_mode.setCurrentIndex(
            win._combo_filter_mode.findData("target_color_hsv")
        )
        assert cfg.image_filter.mode == "target_color_hsv"
        assert win._filter_stack.currentIndex() == 2
        assert win._color_param_stack.currentIndex() == 1
        assert len(win._config.image_filter.color_rules) == MAX_TARGET_COLORS

        win.select_target_color(1)
        win._spin_hsv_hue.setValue(25)
        win._spin_hsv_min_s.setValue(40)
        win._spin_hsv_max_s.setValue(95)
        win._spin_hsv_min_v.setValue(35)
        win._spin_hsv_max_v.setValue(90)
        rule1 = win._config.image_filter.color_rules[1]
        assert rule1.hsv_hue_tolerance == 25
        assert rule1.hsv_min_saturation == 40
        assert rule1.hsv_max_saturation == 95
        assert rule1.hsv_min_value == 35
        assert rule1.hsv_max_value == 90

        # Test Shift+wheel acceleration on ScrubSpinBox (+10)
        wheel_ev = QWheelEvent(
            QPointF(5, 5),
            QPointF(5, 5),
            QPoint(0, 0),
            QPoint(0, 120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.ShiftModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        win._spin_hsv_hue.wheelEvent(wheel_ev)
        assert win._spin_hsv_hue.value() == 35
        assert win._config.image_filter.color_rules[1].hsv_hue_tolerance == 35

        # Reset HSV smart defaults on selected color 1
        win._reset_selected_color_rule()
        assert win._config.image_filter.color_rules[1].hsv_hue_tolerance == 18

        # 8. Tray Pause & Resume hotkeys actions
        assert tray._act_pause_hotkeys.isEnabled()
        assert not tray._act_resume_hotkeys.isEnabled()

        tray._act_pause_hotkeys.trigger()
        assert hotkey_mgr.is_paused
        assert not tray._act_pause_hotkeys.isEnabled()
        assert tray._act_resume_hotkeys.isEnabled()

        tray._act_resume_hotkeys.trigger()
        assert not hotkey_mgr.is_paused
        assert tray._act_pause_hotkeys.isEnabled()
        assert not tray._act_resume_hotkeys.isEnabled()

        # 9. Export config to a separate JSON and import it back cleanly
        export_file = tmp_path / "exported_profile.json"
        win.export_config_to_path(export_file)
        assert export_file.exists()

        win._clear_target_colors()
        assert len(win._config.image_filter.target_colors) == 0
        win.import_config_from_path(export_file)
        assert len(win._config.image_filter.target_colors) == MAX_TARGET_COLORS
        assert load_config(cfg_path).image_filter.target_colors == (
            win._config.image_filter.target_colors
        )

        # 10. Verify hide_to_tray hides the window cleanly
        win.hide_to_tray()
        assert not win.isVisible()
    finally:
        win._force_quit = True
        win.close()
        hotkey_mgr.cleanup()
        worker.shutdown()


def test_edge_tts_engine_switch_voice_browser_pause_and_save_mp3(
    qapp: QApplication, tmp_path: Path
) -> None:
    edge_records: dict[str, Any] = {}
    edge_calls: list[dict[str, Any]] = []
    worker = WinRTWorker(
        ocr_modules=_make_mock_ocr_modules(["測試"]),
        tts_modules=_make_mock_tts_modules({}),
        edge_playback_modules=make_mock_edge_playback_modules(
            edge_records, auto_finish=True
        ),
        edge_tts_module=make_mock_edge_tts_module(edge_calls),
    )
    worker.start()

    cfg_path = tmp_path / "config.json"
    cfg = AppConfig()
    hotkey_mgr = GlobalHotkeyManager(qapp)
    tray = TrayController(create_app_icon(), qapp)
    win = MainWindow(
        config=cfg,
        worker=worker,
        hotkey_manager=hotkey_mgr,
        tray=tray,
        config_path=cfg_path,
    )

    try:
        # 1. Default engine is Edge TTS with zh-CN-XiaoxiaoNeural
        assert cfg.tts.engine == "edge"
        assert cfg.tts.edge_voice_id == DEFAULT_EDGE_VOICE_ID
        assert win._combo_tts_engine.currentData() == "edge"
        assert win._combo_voice.currentData() == DEFAULT_EDGE_VOICE_ID
        assert not win._btn_browse_edge_voices.isHidden()
        assert win._btn_refresh_voices.isHidden()

        # 2. Switch to WinRT engine -> toggles action button & remembers separate voice_id
        winrt_idx = win._combo_tts_engine.findData("winrt")
        win._combo_tts_engine.setCurrentIndex(winrt_idx)
        assert cfg.tts.engine == "winrt"
        assert win._btn_browse_edge_voices.isHidden()
        assert not win._btn_refresh_voices.isHidden()

        # Switch back to Edge -> preserves edge_voice_id
        edge_idx = win._combo_tts_engine.findData("edge")
        win._combo_tts_engine.setCurrentIndex(edge_idx)
        assert cfg.tts.engine == "edge"
        assert win._combo_voice.currentData() == DEFAULT_EDGE_VOICE_ID

        # 3. Open EdgeVoiceBrowserDialog with pre-loaded catalog, search, add & remove
        win._edge_catalog = [
            {
                "label": "Microsoft 晓晓 Online (Natural) - Chinese (Mainland)",
                "id": "zh-CN-XiaoxiaoNeural",
                "locale": "zh-CN",
                "gender": "Female",
            },
            {
                "label": "Microsoft Guy Online (Natural) - English (United States)",
                "id": "en-US-GuyNeural",
                "locale": "en-US",
                "gender": "Male",
            },
        ]
        dialog = win.create_edge_voice_browser()
        try:
            assert dialog._table.rowCount() == 2
            dialog._edit_search.setText("Guy")
            assert dialog._table.rowCount() == 1
            dialog._table.selectRow(0)
            assert dialog._btn_add.isEnabled()
            assert not dialog._btn_remove.isEnabled()

            dialog._on_add_clicked()
            assert cfg.tts.edge_voice_id == "en-US-GuyNeural"
            assert win._combo_voice.currentData() == "en-US-GuyNeural"
            assert dialog._btn_remove.isEnabled()

            dialog._on_remove_clicked()
            assert not any(v.id == "en-US-GuyNeural" for v in win._edge_voices)
            assert cfg.tts.edge_voice_id == DEFAULT_EDGE_VOICE_ID
        finally:
            dialog.close()

        # 4. Playback controls toggle cleanly
        assert not win._btn_pause_tts.isEnabled()
        win._set_playback_controls(speaking=True, paused=False)
        assert win._btn_pause_tts.isEnabled()
        assert win._btn_pause_tts.text() == "暫停"
        win._set_playback_controls(speaking=True, paused=True)
        assert win._btn_pause_tts.text() == "繼續"
        win.stop_speaking()
        assert not win._btn_pause_tts.isEnabled()

        # 5. Save MP3 writes file via worker
        mp3_out = tmp_path / "ocr_export.mp3"
        assert win.save_text_to_mp3("匯出語音測試", mp3_out) is True
        for _ in range(100):
            qapp.processEvents()
            if mp3_out.exists() and not win._is_saving_mp3:
                break
            import time

            time.sleep(0.02)
        assert mp3_out.exists()
        assert mp3_out.read_bytes().startswith(b"MP3[")
        assert win._btn_save_mp3.isEnabled()
    finally:
        win._force_quit = True
        win.close()
        hotkey_mgr.cleanup()
        worker.shutdown()


def test_launch_overlay_hides_and_restores_window_cleanly(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import time

    import win_ocr_tts.ui.main_window as mw_mod

    events: list[str] = []

    def fake_set_transitions(hwnd: int, disabled: bool) -> None:
        events.append(f"transitions:{disabled}")

    def fake_flush_dwm(frames: int = 2) -> None:
        events.append(f"flush:{frames}")

    def fake_capture() -> tuple[Image.Image, CaptureRegion]:
        events.append(f"capture:visible={win.isVisible()}:opacity={win.windowOpacity()}")
        return Image.new("RGB", (64, 64), (10, 20, 30)), CaptureRegion(0, 0, 64, 64)

    monkeypatch.setattr(mw_mod, "set_window_transitions_disabled", fake_set_transitions)
    monkeypatch.setattr(mw_mod, "flush_dwm", fake_flush_dwm)
    monkeypatch.setattr(mw_mod, "capture_virtual_screen", fake_capture)

    worker = WinRTWorker(
        ocr_modules=_make_mock_ocr_modules(["測試"]),
        tts_modules=_make_mock_tts_modules({}),
    )
    worker.start()
    cfg = AppConfig()
    hotkey_mgr = GlobalHotkeyManager(qapp)
    tray = TrayController(create_app_icon(), qapp)
    win = MainWindow(
        config=cfg,
        worker=worker,
        hotkey_manager=hotkey_mgr,
        tray=tray,
        config_path=tmp_path / "config.json",
    )

    try:
        win.show()
        qapp.processEvents()
        assert win.isVisible()

        win.start_interactive_capture(hide_main_window=True)
        assert not win.isVisible()
        assert win.windowOpacity() == 0.0
        assert win._overlay_pending is True
        assert events == ["transitions:True"]

        # Duplicate click during hide delay is ignored
        win.start_interactive_capture(hide_main_window=True)
        assert events == ["transitions:True"]

        for _ in range(50):
            qapp.processEvents()
            if win._active_overlay is not None:
                break
            time.sleep(0.02)

        assert win._active_overlay is not None
        assert win._overlay_pending is False
        assert events == [
            "transitions:True",
            "flush:2",
            "capture:visible=False:opacity=0.0",
        ]

        win._active_overlay._cancel()
        for _ in range(10):
            qapp.processEvents()
        assert win._active_overlay is None
        assert win.isVisible()
        assert win.windowOpacity() == 1.0
        assert events[-1] == "transitions:False"
    finally:
        win._force_quit = True
        win.close()
        hotkey_mgr.cleanup()
        worker.shutdown()
