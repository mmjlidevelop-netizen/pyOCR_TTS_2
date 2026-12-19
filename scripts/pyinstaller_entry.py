"""PyInstaller top-level entrypoint for win-ocr-tts."""

from __future__ import annotations

import sys

from win_ocr_tts.app import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
