"""Unit tests for global hotkey parsing and pause/resume lifecycle."""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from win_ocr_tts.hotkeys import (
    MOD_ALT,
    MOD_CONTROL,
    MOD_SHIFT,
    MOD_WIN,
    GlobalHotkeyManager,
    parse_hotkey,
)


def test_parse_standard_hotkeys() -> None:
    assert parse_hotkey("Ctrl+Alt+S") == (MOD_CONTROL | MOD_ALT, ord("S"))
    assert parse_hotkey("Ctrl+Alt+D") == (MOD_CONTROL | MOD_ALT, ord("D"))
    assert parse_hotkey("Ctrl+Alt+Q") == (MOD_CONTROL | MOD_ALT, ord("Q"))
    assert parse_hotkey("Ctrl+Alt+X") == (MOD_CONTROL | MOD_ALT, ord("X"))
    assert parse_hotkey("Shift+Win+9") == (MOD_SHIFT | MOD_WIN, ord("9"))
    assert parse_hotkey("F8") == (0, 0x77)
    assert parse_hotkey("ctrl + shift + space") == (MOD_CONTROL | MOD_SHIFT, 0x20)


@pytest.mark.parametrize(
    "bad_hotkey",
    [
        "",
        "   ",
        "Ctrl+Alt",
        "Ctrl+S+D",
        "Ctrl+UnknownKey",
    ],
)
def test_parse_invalid_hotkeys_raise(bad_hotkey: str) -> None:
    with pytest.raises(ValueError):
        parse_hotkey(bad_hotkey)


def test_hotkey_manager_pause_and_resume() -> None:
    app = QApplication.instance() or QApplication([])
    mgr = GlobalHotkeyManager(app)
    fired: list[str] = []
    mgr.triggered.connect(fired.append)

    try:
        res = mgr.register_all({"capture_region": "Ctrl+Alt+S"})
        assert res["capture_region"] is None
        assert not mgr.is_paused
        assert len(mgr._id_to_action) == 1
        hid = next(iter(mgr._id_to_action.keys()))
        mgr._handle_hotkey_id(hid)
        assert fired == ["capture_region"]

        # Pause unregisters active hotkeys and suppresses dispatch
        mgr.pause()
        assert mgr.is_paused
        assert len(mgr._id_to_action) == 0
        mgr._handle_hotkey_id(hid)
        assert fired == ["capture_region"]

        # Resume re-registers saved hotkeys and restores dispatch
        res2 = mgr.resume()
        assert res2["capture_region"] is None
        assert not mgr.is_paused
        assert len(mgr._id_to_action) == 1
        new_hid = next(iter(mgr._id_to_action.keys()))
        mgr._handle_hotkey_id(new_hid)
        assert fired == ["capture_region", "capture_region"]
    finally:
        mgr.cleanup()
