"""Headless PySide6 UI tests (runs with QT_QPA_PLATFORM=offscreen)."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent, QWheelEvent
from PySide6.QtWidgets import QApplication

from tests.test_edge_tts import (
    make_mock_edge_playback_modules,
    make_mock_edge_tts_module,
)
from tests.test_ocr_tts import _make_mock_ocr_modules, _make_mock_tts_modules
from win_ocr_tts.config import (
    DEFAULT_EDGE_VOICE_ID,
    AppConfig,
    CaptureRegion,
    load_config,
)
from win_ocr_tts.hotkeys import GlobalHotkeyManager
from win_ocr_tts.ui.color_pill import ColorPillWidget
from win_ocr_tts.ui.main_window import MainWindow
from win_ocr_tts.ui.scrub_spinbox import ScrubLabel
from win_ocr_tts.ui.tray import TrayController, create_app_icon
from win_ocr_tts.worker import WinRTWorker


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


def test_main_window_unified_filter_pills_multi_editor_hover_debounced_ocr_and_controls(
    qapp: QApplication, tmp_path: Path
) -> None:
    tts_records: dict[str, Any] = {}
    worker = WinRTWorker(
        ocr_modules=_make_mock_ocr_modules(["即時 辨識 結果"]),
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
        # 1. Verify filter mode dropdown was removed and single toggle button exists
        assert not hasattr(win, "_combo_filter_mode")
        assert win._btn_toggle_all_colors.isEnabled()
        assert win._btn_toggle_all_colors.text() == "停用"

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

        ctrl_tab = QKeyEvent(
            QEvent.Type.KeyPress, Qt.Key.Key_Tab, Qt.KeyboardModifier.ControlModifier
        )
        win.keyPressEvent(ctrl_tab)
        assert cfg.preview_layout == "horizontal"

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

        win._set_preview_layout_tab("vertical")
        assert win._preview_splitter.orientation() == Qt.Orientation.Vertical

        # 5. Verify right panel stays compact on expand, yet allows resizing up to ~40% width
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

        # 7. Test unlimited color pills (12 colors > old 8-color cap), hex display, and fixed size
        first_rule = win._config.image_filter.color_rules[0]
        first_pill = win._pill_widgets[first_rule.id]
        assert first_pill.width() == ColorPillWidget.PILL_WIDTH
        assert first_pill.height() == ColorPillWidget.PILL_HEIGHT
        assert first_pill._hex_lbl.text() == "#FFFFFF"

        # Right-click menu has Edit, Disable/Enable, Duplicate, Eyedropper replace, Remove
        menu = win._build_color_chip_menu(first_rule.id)
        action_texts = [a.text() for a in menu.actions() if not a.isSeparator()]
        assert any("Edit" in t for t in action_texts)
        assert any("Disable" in t for t in action_texts)
        assert any("Duplicate" in t for t in action_texts)
        assert any("Remove" in t for t in action_texts)

        # Eyedropper replace targeting rule_id
        win._start_eyedropper_replace_rule(first_rule.id)
        assert win._eyedropper_replace_rule_id == first_rule.id
        assert win._btn_eyedropper.isChecked()
        win._preview_raw._loupe.update_sample(sample_img, 15, 10, QPoint(200, 200))
        assert win._preview_raw._loupe._center_rgb == (255, 255, 255)

        win._on_color_picked_from_preview(250, 210, 40)
        assert first_rule.rgb == (250, 210, 40)
        assert first_pill._hex_lbl.text() == "#FAD228"
        assert win._eyedropper_replace_rule_id is None
        assert not win._btn_eyedropper.isChecked()

        # Middle-click on pill toggles enable/disable
        mid_event = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(10, 10),
            QPointF(10, 10),
            Qt.MouseButton.MiddleButton,
            Qt.MouseButton.MiddleButton,
            Qt.KeyboardModifier.NoModifier,
        )
        first_pill.mousePressEvent(mid_event)
        assert first_rule.enabled is False
        assert "line-through" in first_pill._hex_lbl.styleSheet()
        assert "#eab308" in first_pill.styleSheet()
        first_pill.mousePressEvent(mid_event)
        assert first_rule.enabled is True
        assert "#22c55e" in first_pill.styleSheet()

        # Duplicate rule -> creates distinct rule with identical RGB
        dup_rule = win.duplicate_color_rule(first_rule.id)
        assert dup_rule is not None
        assert dup_rule.id != first_rule.id
        assert dup_rule.rgb == first_rule.rgb
        assert len(win._config.image_filter.color_rules) == 2

        # Add 10 more colors -> 12 total (proving no 8-color limit!)
        for i in range(10):
            win.add_target_color(i * 20, 100, 200)
        assert len(win._config.image_filter.color_rules) == 12
        assert len(win._pill_widgets) == 12

        # 8. Hover preview popup with color_filter_test.webp & Alt Before/After toggle
        win._hover_popup.show_for_rule(first_rule, win._pill_widgets[first_rule.id])
        assert win._hover_popup.isVisible()
        assert win._hover_popup.is_showing_before is False
        alt_press = QKeyEvent(
            QEvent.Type.KeyPress, Qt.Key.Key_Alt, Qt.KeyboardModifier.AltModifier
        )
        assert win._hover_popup.eventFilter(win, alt_press) is True
        assert win._hover_popup.is_showing_before is True
        assert win._hover_popup.eventFilter(win, alt_press) is True
        assert win._hover_popup.is_showing_before is False
        win._hover_popup.hide()

        # 9. Multi-open modeless ColorRuleEditorWindow + debounced silent OCR (no TTS!)
        win._txt_ocr_result.clear()
        tts_records.clear()
        # Use short debounce interval in test so it triggers swiftly
        win._ocr_debounce_timer.setInterval(40)
        win._preview_debounce_timer.setInterval(10)

        # Single left-click on pill opens its modeless editor window
        left_click = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(10, 10),
            QPointF(10, 10),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        win._pill_widgets[first_rule.id].mousePressEvent(left_click)
        editor1 = win._open_editors.get(first_rule.id)
        editor2 = win.open_color_editor(dup_rule.id)
        assert editor1 is not None and editor2 is not None
        assert editor1 is not editor2
        assert len(win._open_editors) == 2
        # Re-opening same rule returns existing editor instance
        assert win.open_color_editor(first_rule.id) is editor1

        # Edit rule 1 in RGB mode and rule 2 in HSV mode independently
        editor1._spin_rgb_tol.setValue(72)
        editor1._spin_rgb_min_b.setValue(180)
        editor1._spin_rgb_max_b.setValue(120)  # pulls min down to 120
        assert editor1._spin_rgb_min_b.value() == 120
        assert first_rule.rgb_tolerance == 72
        assert first_rule.rgb_min_brightness == 120

        editor2._set_rule_mode("hsv")
        assert dup_rule.mode == "hsv"
        assert first_rule.mode == "rgb"

        # Verify enabled/disabled button shows green (enabled) vs yellow (disabled)
        assert "已啟用" in editor1._chk_enabled.text()
        assert "#22c55e" in editor1._chk_enabled.styleSheet()
        editor1._chk_enabled.setChecked(False)
        assert first_rule.enabled is False
        assert "已停用" in editor1._chk_enabled.text()
        assert "#facc15" in editor1._chk_enabled.styleSheet()
        editor1._chk_enabled.setChecked(True)
        assert first_rule.enabled is True
        editor2._spin_hsv_hue.setValue(25)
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
        editor2._spin_hsv_hue.wheelEvent(wheel_ev)
        assert dup_rule.hsv_hue_tolerance == 35

        # Wait for debounced silent OCR to finish -> updates textbox, NEVER triggers TTS
        for _ in range(100):
            qapp.processEvents()
            if win._txt_ocr_result.toPlainText().strip():
                break
            time.sleep(0.02)
        assert win._txt_ocr_result.toPlainText().strip() == "即時辨識結果"
        assert tts_records == {}

        # Removing dup_rule automatically closes its open editor window
        assert win.remove_color_rule(dup_rule.id) is True
        assert dup_rule.id not in win._open_editors
        assert first_rule.id in win._open_editors
        assert len(win._config.image_filter.color_rules) == 11

        # 9b. Test single-button "停用" <-> "還原" preserves exact previous enabled set
        second_rule = win._config.image_filter.color_rules[1]
        win.toggle_color_rule_enabled(second_rule.id)
        assert second_rule.enabled is False
        assert first_rule.enabled is True
        assert win._btn_toggle_all_colors.text() == "停用"

        assert win.toggle_disable_or_restore_all() is True
        assert all(not r.enabled for r in win._config.image_filter.color_rules)
        assert win._btn_toggle_all_colors.text() == "還原"
        assert "#22c55e" in win._btn_toggle_all_colors.styleSheet()
        assert editor1._chk_enabled.isChecked() is False
        assert win._lbl_color_count.text() == "已保留顏色（啟用 0 / 共 11 色）："

        assert win.toggle_disable_or_restore_all() is True
        assert first_rule.enabled is True
        assert second_rule.enabled is False
        assert win._btn_toggle_all_colors.text() == "停用"
        assert "#eab308" in win._btn_toggle_all_colors.styleSheet()
        assert editor1._chk_enabled.isChecked() is True

        # 9c. Test ScrubLabel drag throttling (periodic tick + immediate mouse-up commit, no TTS)
        win._drag_throttle_timer.setInterval(80)
        win._txt_ocr_result.clear()
        tts_records.clear()
        scrub_labels = editor1.findChildren(ScrubLabel)
        tol_label = next(lbl for lbl in scrub_labels if lbl._target is editor1._spin_rgb_tol)
        start_tol = editor1._spin_rgb_tol.value()

        # Press and drag right by 30px (+10 units)
        tol_label.mousePressEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonPress,
                QPointF(5, 5),
                QPointF(100, 100),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        tol_label.mouseMoveEvent(
            QMouseEvent(
                QEvent.Type.MouseMove,
                QPointF(35, 5),
                QPointF(130, 100),
                Qt.MouseButton.NoButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        assert editor1._spin_rgb_tol.value() == min(255, start_tol + 10)
        assert editor1._is_scrubbing is True
        assert win._drag_throttle_timer.isActive()
        assert win._drag_dirty is True

        # Wait for periodic drag tick -> runs silent OCR while still dragging
        for _ in range(100):
            qapp.processEvents()
            if win._txt_ocr_result.toPlainText().strip():
                break
            time.sleep(0.02)
        assert win._txt_ocr_result.toPlainText().strip() == "即時辨識結果"
        assert tts_records == {}

        # Drag further and release mouse -> stops throttle timer and triggers final silent OCR
        win._txt_ocr_result.clear()
        tol_label.mouseMoveEvent(
            QMouseEvent(
                QEvent.Type.MouseMove,
                QPointF(50, 5),
                QPointF(145, 100),
                Qt.MouseButton.NoButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        tol_label.mouseReleaseEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonRelease,
                QPointF(50, 5),
                QPointF(145, 100),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        assert editor1._is_scrubbing is False
        assert not win._drag_throttle_timer.isActive()
        for _ in range(100):
            qapp.processEvents()
            if win._txt_ocr_result.toPlainText().strip():
                break
            time.sleep(0.02)
        assert win._txt_ocr_result.toPlainText().strip() == "即時辨識結果"
        assert tts_records == {}

        # 10. Tray Pause & Resume hotkeys actions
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

        # 11. Export config to a separate JSON and import it back cleanly
        export_file = tmp_path / "exported_profile.json"
        win.export_config_to_path(export_file)
        assert export_file.exists()

        win._clear_target_colors()
        assert len(win._config.image_filter.color_rules) == 0
        assert len(win._open_editors) == 0

        win.import_config_from_path(export_file)
        assert len(win._config.image_filter.color_rules) == 11
        assert load_config(cfg_path).image_filter.color_rules == (
            win._config.image_filter.color_rules
        )

        # 12. Verify hide_to_tray hides the window cleanly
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
            time.sleep(0.02)
        assert mp3_out.exists()
        assert mp3_out.read_bytes().startswith(b"MP3[")
        assert win._btn_save_mp3.isEnabled()
    finally:
        win._force_quit = True
        win.close()
        hotkey_mgr.cleanup()
        worker.shutdown()


def test_debug_tab_manual_and_auto_capture_archive(
    qapp: QApplication, tmp_path: Path
) -> None:
    import json

    from PySide6.QtWidgets import QTabWidget

    from win_ocr_tts.capture_archive import get_auto_capture_stats

    worker = WinRTWorker(
        ocr_modules=_make_mock_ocr_modules(["除 錯 存 檔 測 試"]),
        tts_modules=_make_mock_tts_modules({}),
    )
    worker.start()

    cfg_path = tmp_path / "cfg" / "config.json"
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
        # 1. Verify Debug tab exists in right-side QTabWidget
        tabs = win.findChild(QTabWidget)
        assert tabs is not None
        tab_titles = [tabs.tabText(i) for i in range(tabs.count())]
        assert "除錯" in tab_titles

        # 2. Manual save writes before/after PNG + meta.json into chosen directory
        manual_dir = tmp_path / "manual_exports"
        bundle = win.save_current_capture_pair(manual_dir)
        assert bundle is not None
        assert bundle.before_path.is_file()
        assert bundle.after_path.is_file()
        assert bundle.meta_path.is_file()
        assert cfg.capture_archive.last_manual_dir == str(manual_dir)

        # 3. Enable auto-save, set custom count/MB limits, run a real capture OCR
        assert cfg.capture_archive.auto_save is False
        win._chk_auto_save_captures.setChecked(True)
        win._spin_auto_save_max_count.setValue(25)
        win._spin_auto_save_max_mb.setValue(80)
        assert cfg.capture_archive.auto_save is True
        assert cfg.capture_archive.max_count == 25
        assert cfg.capture_archive.max_mb == 80

        sample = Image.new("RGB", (64, 32), (240, 240, 240))
        win._set_captured_image(
            sample, run_ocr=True, speak_after=False, allow_auto_save=True
        )
        for _ in range(100):
            qapp.processEvents()
            count, _ = get_auto_capture_stats(win.get_auto_save_dir())
            if count >= 1:
                break
            time.sleep(0.02)

        auto_dir = win.get_auto_save_dir()
        count, total_bytes = get_auto_capture_stats(auto_dir)
        assert count == 1
        assert total_bytes > 0
        meta_files = list(auto_dir.glob("*_auto_meta.json"))
        assert len(meta_files) == 1
        meta = json.loads(meta_files[0].read_text(encoding="utf-8"))
        assert meta["ocr_text"] == "除錯存檔測試"
        assert "1 筆" in win._lbl_auto_save_stats.text()
        assert "上限 25 筆 / 80 MB" in win._lbl_auto_save_stats.text()
        assert win._btn_clear_auto_captures.isEnabled()

        # 4. Clear auto-saved captures removes auto files but keeps manual exports
        removed, _ = win.clear_auto_saved_captures()
        assert removed == 1
        assert get_auto_capture_stats(auto_dir) == (0, 0)
        assert "0 筆" in win._lbl_auto_save_stats.text()
        assert not win._btn_clear_auto_captures.isEnabled()
        assert bundle.before_path.is_file()
    finally:
        win._force_quit = True
        win.close()
        hotkey_mgr.cleanup()
        worker.shutdown()


def test_dialogs_temporarily_suspend_global_hotkeys(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from PySide6.QtWidgets import QFileDialog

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
        observed_export: list[bool] = []
        observed_save_pair: list[bool] = []

        def fake_save_file(*_args, **_kwargs) -> tuple[str, str]:
            observed_export.append(win._hotkey_manager.is_suspended)
            return ("", "")

        def fake_existing_dir(*_args, **_kwargs) -> str:
            observed_save_pair.append(win._hotkey_manager.is_suspended)
            return ""

        monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(fake_save_file))
        monkeypatch.setattr(
            QFileDialog, "getExistingDirectory", staticmethod(fake_existing_dir)
        )

        assert not win._hotkey_manager.is_suspended
        win.export_config_dialog()
        assert observed_export == [True]
        assert not win._hotkey_manager.is_suspended

        win._save_capture_pair_dialog()
        assert observed_save_pair == [True]
        assert not win._hotkey_manager.is_suspended
    finally:
        win._force_quit = True
        win.close()
        hotkey_mgr.cleanup()
        worker.shutdown()


def test_color_rule_editor_preview_scales_when_resized(qapp: QApplication) -> None:
    from win_ocr_tts.config import ColorFilterRule
    from win_ocr_tts.ui.color_rule_editor import ColorRuleEditorWindow

    dlg = ColorRuleEditorWindow(ColorFilterRule.from_rgb((255, 200, 30), mode="hsv"))
    try:
        dlg.show()
        qapp.processEvents()
        initial_pm = dlg._lbl_mini_preview.pixmap().size()
        assert initial_pm.width() > 350

        dlg.resize(960, 760)
        qapp.processEvents()
        enlarged_pm = dlg._lbl_mini_preview.pixmap().size()
        assert enlarged_pm.width() > initial_pm.width() + 250
        assert enlarged_pm.height() > initial_pm.height() + 150

        dlg.resize(480, 515)
        qapp.processEvents()
        shrunk_pm = dlg._lbl_mini_preview.pixmap().size()
        assert shrunk_pm == initial_pm
    finally:
        dlg.close()


def test_named_presets_ui_save_load_and_delete(
    qapp: QApplication, tmp_path: Path
) -> None:
    from win_ocr_tts.config import ColorFilterRule, get_presets_dir

    worker = WinRTWorker(
        ocr_modules=_make_mock_ocr_modules(["預設集測試"]),
        tts_modules=_make_mock_tts_modules({}),
    )
    worker.start()

    cfg_dir = tmp_path / "appcfg"
    cfg_path = cfg_dir / "config.json"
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
        # Initially no saved presets: dropdown & load/delete disabled
        assert not win._combo_presets.isEnabled()
        assert not win._btn_load_preset.isEnabled()
        assert not win._btn_delete_preset.isEnabled()

        # Modify config and save as named preset "遊戲A"
        win._config.preview_layout = "horizontal"
        win._config.image_filter.color_rules = [
            ColorFilterRule.from_rgb((255, 220, 40), mode="hsv")
        ]
        saved_path = win.save_preset("遊戲A")
        assert saved_path.parent == get_presets_dir(cfg_dir)
        assert saved_path.is_file()
        assert win._combo_presets.isEnabled()
        assert win._btn_load_preset.isEnabled()
        assert win._btn_delete_preset.isEnabled()
        assert win._combo_presets.currentData() == "遊戲A"

        # Change active config and save second preset "閱讀模式"
        win._config.preview_layout = "raw_only"
        win._config.image_filter.color_rules = [
            ColorFilterRule.from_rgb((0, 0, 0), mode="rgb")
        ]
        win.save_preset("閱讀模式")
        items = [
            win._combo_presets.itemData(i)
            for i in range(win._combo_presets.count())
        ]
        assert set(items) == {"遊戲A", "閱讀模式"}

        # Select "遊戲A" in dropdown and load via click handler
        win._combo_presets.setCurrentIndex(win._combo_presets.findData("遊戲A"))
        win._on_load_preset_clicked()
        assert win._config.preview_layout == "horizontal"
        assert len(win._config.image_filter.color_rules) == 1
        assert win._config.image_filter.color_rules[0].rgb == (255, 220, 40)
        assert win._config.image_filter.color_rules[0].mode == "hsv"
        assert load_config(cfg_path).preview_layout == "horizontal"

        # Delete both presets -> returns cleanly to empty disabled state
        assert win.delete_preset("遊戲A") is True
        assert win.delete_preset("閱讀模式") is True
        assert not win._combo_presets.isEnabled()
        assert not win._btn_load_preset.isEnabled()
        assert not win._btn_delete_preset.isEnabled()
    finally:
        win._force_quit = True
        win.close()
        hotkey_mgr.cleanup()
        worker.shutdown()
