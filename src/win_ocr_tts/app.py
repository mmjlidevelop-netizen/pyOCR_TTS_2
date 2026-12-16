"""Application entrypoint for win-ocr-tts."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication

from .config import (
    AppConfig,
    get_default_config_path,
    load_config,
    load_config_strict,
    save_config,
)
from .hotkeys import GlobalHotkeyManager
from .ui.main_window import MainWindow
from .ui.tray import TrayController, create_app_icon
from .worker import WinRTWorker


def parse_cli_args(argv: list[str] | None = None) -> tuple[argparse.Namespace, list[str]]:
    """Parse CLI options while preserving unknown Qt arguments."""
    parser = argparse.ArgumentParser(
        prog="win-ocr-tts",
        description="Windows 11 離線截圖 + 影像濾鏡 + 原生 OCR + 原生 TTS 桌面工具",
    )
    parser.add_argument(
        "-c",
        "--config",
        type=Path,
        default=None,
        help="啟動時導入指定的設定檔 (.json)，套用至程式並保存為目前設定",
    )
    return parser.parse_known_args(argv)


def resolve_startup_config(
    import_config_path: Path | None,
    default_config_path: Path | None = None,
) -> tuple[AppConfig, Path]:
    """Load default config or import an exported config JSON into the app."""
    target_path = default_config_path or get_default_config_path()
    if import_config_path is not None:
        config = load_config_strict(import_config_path)
        save_config(config, target_path)
        return config, target_path
    return load_config(target_path), target_path


def main(argv: list[str] | None = None) -> int:
    args, qt_args = parse_cli_args(argv)
    try:
        config, config_path = resolve_startup_config(args.config)
    except Exception as exc:
        print(f"[win-ocr-tts] 無法導入設定檔：{exc}", file=sys.stderr)
        return 2

    app = QApplication([sys.argv[0], *qt_args])
    app.setApplicationName("win-ocr-tts")
    app.setQuitOnLastWindowClosed(False)

    icon = create_app_icon()
    app.setWindowIcon(icon)

    worker = WinRTWorker()
    worker.start()

    hotkey_manager = GlobalHotkeyManager(app)
    tray = TrayController(icon, app)
    tray.show()

    window = MainWindow(
        config=config,
        worker=worker,
        hotkey_manager=hotkey_manager,
        tray=tray,
        config_path=config_path,
    )
    if args.config is not None:
        window.statusBar().showMessage(f"已從命令列導入設定檔：{args.config}")

    if config.start_minimized:
        window.hide()
    else:
        window.show()

    exit_code = app.exec()
    hotkey_manager.cleanup()
    worker.shutdown()
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
