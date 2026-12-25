"""Windows native global hotkeys using user32.RegisterHotKey and Qt nativeEventFilter."""

from __future__ import annotations

import ctypes
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication, QObject, Signal

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312

_MODIFIER_MAP: dict[str, int] = {
    "alt": MOD_ALT,
    "ctrl": MOD_CONTROL,
    "control": MOD_CONTROL,
    "shift": MOD_SHIFT,
    "win": MOD_WIN,
    "meta": MOD_WIN,
    "super": MOD_WIN,
}

_SPECIAL_VK_MAP: dict[str, int] = {
    "backspace": 0x08,
    "tab": 0x09,
    "enter": 0x0D,
    "return": 0x0D,
    "pause": 0x13,
    "esc": 0x1B,
    "escape": 0x1B,
    "space": 0x20,
    "pgup": 0x21,
    "pageup": 0x21,
    "pgdown": 0x22,
    "pagedown": 0x22,
    "end": 0x23,
    "home": 0x24,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "printscreen": 0x2C,
    "ins": 0x2D,
    "insert": 0x2D,
    "del": 0x2E,
    "delete": 0x2E,
    "numpad0": 0x60,
    "numpad1": 0x61,
    "numpad2": 0x62,
    "numpad3": 0x63,
    "numpad4": 0x64,
    "numpad5": 0x65,
    "numpad6": 0x66,
    "numpad7": 0x67,
    "numpad8": 0x68,
    "numpad9": 0x69,
    ";": 0xBA,
    "=": 0xBB,
    ",": 0xBC,
    "-": 0xBD,
    ".": 0xBE,
    "/": 0xBF,
    "`": 0xC0,
    "[": 0xDB,
    "\\": 0xDC,
    "]": 0xDD,
    "'": 0xDE,
}

for _i in range(1, 25):
    _SPECIAL_VK_MAP[f"f{_i}"] = 0x6F + _i


def parse_hotkey(hotkey_str: str) -> tuple[int, int]:
    """Parse a human-readable hotkey string (e.g. 'Ctrl+Alt+S') into (modifiers, vk).

    Raises ValueError if the expression is empty, malformed, or unsupported.
    """
    raw = (hotkey_str or "").strip()
    if not raw:
        raise ValueError("快捷鍵不可為空。")

    parts = [p.strip() for p in raw.split("+") if p.strip()]
    if not parts:
        raise ValueError(f"無效的快捷鍵格式: '{hotkey_str}'")

    modifiers = 0
    vk: int | None = None

    for part in parts:
        low = part.lower()
        if low in _MODIFIER_MAP:
            modifiers |= _MODIFIER_MAP[low]
            continue

        if vk is not None:
            raise ValueError(f"快捷鍵只能包含一個主按鍵: '{hotkey_str}'")

        if len(part) == 1 and part.isascii() and part.isalnum():
            vk = ord(part.upper())
        elif low in _SPECIAL_VK_MAP:
            vk = _SPECIAL_VK_MAP[low]
        else:
            raise ValueError(f"不支援的按鍵名稱 '{part}'（來源: '{hotkey_str}'）")

    if vk is None:
        raise ValueError(f"快捷鍵缺少主按鍵（僅有修飾鍵）: '{hotkey_str}'")

    return modifiers, vk


class _WinHotkeyEventFilter(QAbstractNativeEventFilter):
    """Qt native event filter that intercepts Win32 WM_HOTKEY messages."""

    def __init__(self, on_hotkey_id: Callable[[int], None]) -> None:
        super().__init__()
        self._on_hotkey_id = on_hotkey_id

    def nativeEventFilter(self, eventType: bytes, message: object) -> tuple[bool, int]:
        if sys.platform == "win32" and eventType in (
            b"windows_generic_MSG",
            b"windows_dispatcher_MSG",
        ):
            from ctypes import wintypes

            msg = wintypes.MSG.from_address(int(message))  # type: ignore[arg-type]
            if msg.message == WM_HOTKEY:
                self._on_hotkey_id(int(msg.wParam))
                return True, 0
        return False, 0


class GlobalHotkeyManager(QObject):
    """Registers and dispatches Windows global hotkeys without admin privileges."""

    triggered = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._id_to_action: dict[int, str] = {}
        self._last_bindings: dict[str, str] = {}
        self._paused = False
        self._suspend_count = 0
        self._next_id = 1001
        self._filter = _WinHotkeyEventFilter(self._handle_hotkey_id)
        app = QCoreApplication.instance()
        if app is not None:
            app.installNativeEventFilter(self._filter)

    @property
    def is_paused(self) -> bool:
        return self._paused

    @property
    def is_suspended(self) -> bool:
        return self._suspend_count > 0

    def _handle_hotkey_id(self, hotkey_id: int) -> None:
        if self._paused or self._suspend_count > 0:
            return
        action = self._id_to_action.get(hotkey_id)
        if action:
            self.triggered.emit(action)

    @contextmanager
    def suspend_temporarily(self) -> Iterator[None]:
        """Temporarily unregister global hotkeys while modal dialogs/inputs are active.

        Supports nesting and preserves any explicit user-triggered pause state.
        """
        self._suspend_count += 1
        if self._suspend_count == 1 and not self._paused:
            self.unregister_all()
        try:
            yield
        finally:
            self._suspend_count = max(0, self._suspend_count - 1)
            if self._suspend_count == 0 and not self._paused:
                self.register_all(self._last_bindings)

    def pause(self) -> None:
        """Temporarily disable and unregister all global hotkeys."""
        self._paused = True
        self.unregister_all()

    def resume(self) -> dict[str, str | None]:
        """Re-enable and re-register the saved global hotkeys."""
        self._paused = False
        return self.register_all(self._last_bindings)

    def unregister_all(self) -> None:
        if sys.platform == "win32":
            user32 = ctypes.windll.user32
            for hid in list(self._id_to_action.keys()):
                try:
                    user32.UnregisterHotKey(None, hid)
                except Exception:
                    pass
        self._id_to_action.clear()

    def register_all(self, bindings: dict[str, str]) -> dict[str, str | None]:
        """Unregister old hotkeys and register new bindings (unless paused).

        Returns a dict mapping action name -> None on success, or error string on failure.
        """
        self._last_bindings = dict(bindings)
        self.unregister_all()
        results: dict[str, str | None] = {}
        seen_combos: dict[tuple[int, int], str] = {}

        for action, hotkey_str in bindings.items():
            cleaned = (hotkey_str or "").strip()
            if not cleaned:
                results[action] = None
                continue

            try:
                modifiers, vk = parse_hotkey(cleaned)
            except ValueError as exc:
                results[action] = str(exc)
                continue

            combo = (modifiers, vk)
            if combo in seen_combos:
                results[action] = f"快捷鍵與 '{seen_combos[combo]}' 重複"
                continue

            if self._paused or self._suspend_count > 0:
                seen_combos[combo] = action
                results[action] = None
                continue

            if sys.platform == "win32":
                hid = self._next_id
                self._next_id += 1
                ok = ctypes.windll.user32.RegisterHotKey(
                    None, hid, modifiers | MOD_NOREPEAT, vk
                )
                if not ok:
                    results[action] = (
                        f"無法註冊 '{cleaned}'（可能已被其他程式佔用）"
                    )
                    continue
                self._id_to_action[hid] = action
            else:
                hid = self._next_id
                self._next_id += 1
                self._id_to_action[hid] = action

            seen_combos[combo] = action
            results[action] = None

        return results

    def cleanup(self) -> None:
        self.unregister_all()
        app = QCoreApplication.instance()
        if app is not None:
            app.removeNativeEventFilter(self._filter)
