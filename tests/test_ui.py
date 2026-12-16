"""Headless PySide6 UI tests (runs with QT_QPA_PLATFORM=offscreen)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication

from tests.test_ocr_tts import _make_mock_ocr_modules, _make_mock_tts_modules
from win_ocr_tts.config import MAX_TARGET_COLORS, AppConfig, CaptureRegion, load_config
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
        # 1. Verify strictly the 3 requested filter modes exist
        modes = [
            win._combo_filter_mode.itemData(i)
            for i in range(win._combo_filter_mode.count())
        ]
        assert modes == ["white_text", "target_color", "none"]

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

        # 5. Verify right panel stays fixed width when expanding/maximizing window
        win.resize(1120, 720)
        qapp.processEvents()
        left_w_small = win._left_panel.width()
        right_w_small = win._right_tabs.width()

        win.resize(1920, 1080)
        qapp.processEvents()
        left_w_large = win._left_panel.width()
        right_w_large = win._right_tabs.width()

        assert left_w_large > left_w_small + 600
        assert right_w_large <= 420
        assert abs(right_w_large - right_w_small) <= 40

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
