"""Screen capture utilities using mss and Win32 physical cursor coordinates."""

from __future__ import annotations

import ctypes
import sys

import mss
from PIL import Image

from .config import CaptureRegion


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


_DWMWA_TRANSITIONS_FORCEDISABLED = 3


def set_window_transitions_disabled(hwnd: int, disabled: bool) -> None:
    """Disable or re-enable Windows DWM show/hide transition animations for a window."""
    if sys.platform != "win32" or not hwnd:
        return
    try:
        val = ctypes.c_int(1 if disabled else 0)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(int(hwnd)),
            ctypes.c_uint(_DWMWA_TRANSITIONS_FORCEDISABLED),
            ctypes.byref(val),
            ctypes.c_uint(ctypes.sizeof(val)),
        )
    except Exception:
        pass


def flush_dwm(frames: int = 2) -> None:
    """Wait for Windows DWM to finish compositing pending window visibility changes."""
    if sys.platform != "win32":
        return
    try:
        for _ in range(max(1, int(frames))):
            ctypes.windll.dwmapi.DwmFlush()
    except Exception:
        pass


def get_physical_cursor_pos() -> tuple[int, int] | None:
    """Return physical screen cursor coordinates via Win32 GetCursorPos.

    Returns None on non-Windows platforms.
    """
    if sys.platform != "win32":
        return None
    point = _POINT()
    if ctypes.windll.user32.GetCursorPos(ctypes.byref(point)):
        return (int(point.x), int(point.y))
    return None


def capture_region(region: CaptureRegion) -> Image.Image:
    """Capture a rectangular physical-pixel region of the screen as an RGB PIL Image."""
    if not region.is_valid():
        raise ValueError(f"無效的截圖區域: {region}")

    with mss.mss() as sct:
        shot = sct.grab(region.to_mss_monitor())
        return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")


def capture_virtual_screen() -> tuple[Image.Image, CaptureRegion]:
    """Capture the entire virtual desktop spanning all monitors."""
    with mss.mss() as sct:
        mon = sct.monitors[0]
        region = CaptureRegion(
            left=int(mon["left"]),
            top=int(mon["top"]),
            width=int(mon["width"]),
            height=int(mon["height"]),
        )
        shot = sct.grab(mon)
        image = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
        return image, region
