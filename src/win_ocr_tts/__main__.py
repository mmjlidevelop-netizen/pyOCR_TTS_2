"""Allow launching via `python -m win_ocr_tts`."""

from .app import main

if __name__ == "__main__":
    raise SystemExit(main())
