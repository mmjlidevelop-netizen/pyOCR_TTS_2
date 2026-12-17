"""PySide6 modal dialog for browsing, previewing, adding, and removing Microsoft Edge voices."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..config import TtsSettings
from ..edge_voices import (
    LOCAL_EDGE_VOICES_FILE,
    EdgeVoiceEntry,
    add_local_edge_voice,
    filter_edge_catalog,
    remove_local_edge_voice,
)
from ..worker import WinRTWorker

DIALOG_EXTRA_STYLESHEET = """
QTableWidget {
    background-color: #0b1220;
    alternate-background-color: #111c33;
    border: 1px solid #334155;
    border-radius: 6px;
    gridline-color: #1e293b;
    color: #f1f5f9;
    selection-background-color: #2563eb;
    selection-color: #ffffff;
}
QHeaderView::section {
    background-color: #1e293b;
    color: #cbd5e1;
    border: none;
    border-right: 1px solid #334155;
    border-bottom: 1px solid #334155;
    padding: 6px 8px;
    font-weight: 600;
}
"""


class _DialogSignalBridge(QObject):
    """Marshals background worker callbacks safely onto the Qt main thread."""

    catalog_loaded = Signal(object)
    catalog_error = Signal(str)
    preview_started = Signal(int, str)
    preview_finished = Signal(int, str)
    preview_error = Signal(int, str)


class EdgeVoiceBrowserDialog(QDialog):
    """Modal dialog to search, preview, add, and remove Microsoft Edge Neural voices."""

    def __init__(
        self,
        worker: WinRTWorker,
        config_dir: Path,
        current_voices: list[EdgeVoiceEntry],
        tts_settings_provider: Callable[[], TtsSettings],
        on_voices_changed: Callable[[list[EdgeVoiceEntry], str | None], None],
        initial_catalog: list[dict[str, str]] | None = None,
        on_catalog_loaded: Callable[[list[dict[str, str]]], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._worker = worker
        self._config_dir = config_dir
        self._voices: list[EdgeVoiceEntry] = list(current_voices)
        self._tts_settings_provider = tts_settings_provider
        self._on_voices_changed = on_voices_changed
        self._on_catalog_loaded_cb = on_catalog_loaded

        self._catalog: list[dict[str, str]] = (
            list(initial_catalog) if initial_catalog else []
        )
        self._filtered: list[dict[str, str]] = []
        self._closed = False
        self._preview_req_id = 0

        self._bridge = _DialogSignalBridge(self)
        self._bridge.catalog_loaded.connect(self._handle_catalog_loaded)
        self._bridge.catalog_error.connect(self._handle_catalog_error)
        self._bridge.preview_started.connect(self._handle_preview_started)
        self._bridge.preview_finished.connect(self._handle_preview_finished)
        self._bridge.preview_error.connect(self._handle_preview_error)

        self.setWindowTitle("瀏覽與新增 Microsoft Edge 神經語音")
        self.resize(820, 520)
        self.setMinimumSize(640, 420)
        self.setModal(True)
        if parent is not None and parent.styleSheet():
            self.setStyleSheet(parent.styleSheet() + "\n" + DIALOG_EXTRA_STYLESHEET)
        else:
            self.setStyleSheet(DIALOG_EXTRA_STYLESHEET)

        self._build_ui()

        if self._catalog:
            self._populate_locales()
            self._refresh_table()
        else:
            self._load_catalog_async()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 12)
        layout.setSpacing(10)

        # Search & Locale filter bar
        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)
        filter_row.addWidget(QLabel("搜尋："))
        self._edit_search = QLineEdit()
        self._edit_search.setPlaceholderText("輸入語音名稱、ID、語系或性別（例如 zh-TW, Xiaoxiao, ja-JP）...")
        self._edit_search.textChanged.connect(self._refresh_table)
        filter_row.addWidget(self._edit_search, stretch=1)

        filter_row.addWidget(QLabel("語系："))
        self._combo_locale = QComboBox()
        self._combo_locale.addItem("全部", "All")
        self._combo_locale.setMinimumWidth(120)
        self._combo_locale.currentIndexChanged.connect(self._refresh_table)
        filter_row.addWidget(self._combo_locale)
        layout.addLayout(filter_row)

        # Voices Table
        self._table = QTableWidget(0, 5)
        self._table.setHorizontalHeaderLabels(
            ["語音名稱", "語音 ID", "語系", "性別", "狀態"]
        )
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setAlternatingRowColors(True)
        self._table.verticalHeader().setVisible(False)

        header = self._table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)

        self._table.itemSelectionChanged.connect(self._update_buttons)
        self._table.cellDoubleClicked.connect(lambda _r, _c: self._on_add_clicked())
        layout.addWidget(self._table, stretch=1)

        # Action bar
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)

        self._btn_preview = QPushButton("試聽")
        self._btn_preview.setEnabled(False)
        self._btn_preview.clicked.connect(self._on_preview_clicked)
        btn_row.addWidget(self._btn_preview)

        self._btn_add = QPushButton("新增語音")
        self._btn_add.setObjectName("primaryBtn")
        self._btn_add.setEnabled(False)
        self._btn_add.clicked.connect(self._on_add_clicked)
        btn_row.addWidget(self._btn_add)

        self._btn_remove = QPushButton("移除")
        self._btn_remove.setObjectName("dangerBtn")
        self._btn_remove.setEnabled(False)
        self._btn_remove.clicked.connect(self._on_remove_clicked)
        btn_row.addWidget(self._btn_remove)

        btn_row.addStretch(1)

        self._btn_close = QPushButton("關閉")
        self._btn_close.clicked.connect(self.accept)
        btn_row.addWidget(self._btn_close)
        layout.addLayout(btn_row)

        self._lbl_info = QLabel("正在從 Microsoft Edge TTS 載入線上語音目錄...")
        self._lbl_info.setObjectName("hintLabel")
        self._lbl_info.setWordWrap(True)
        layout.addWidget(self._lbl_info)

    def _load_catalog_async(self) -> None:
        self._worker.submit_fetch_edge_catalog(
            on_done=lambda cat: self._bridge.catalog_loaded.emit(cat),
            on_error=lambda err: self._bridge.catalog_error.emit(err),
        )

    def _handle_catalog_loaded(self, catalog: list[dict[str, str]]) -> None:
        if self._closed:
            return
        self._catalog = list(catalog)
        if self._on_catalog_loaded_cb is not None:
            self._on_catalog_loaded_cb(self._catalog)
        self._populate_locales()
        self._refresh_table()

    def _handle_catalog_error(self, error_message: str) -> None:
        if self._closed:
            return
        self._lbl_info.setText(f"無法載入線上語音目錄：{error_message}")
        QMessageBox.warning(
            self,
            "載入 Edge 語音目錄失敗",
            f"無法從 Microsoft Edge TTS 取得語音清單，請確認網路連線正常。\n\n詳細資訊：\n{error_message}",
        )

    def _populate_locales(self) -> None:
        current_loc = str(self._combo_locale.currentData() or "All")
        locales = sorted(
            {item["locale"] for item in self._catalog if item.get("locale")}
        )
        self._combo_locale.blockSignals(True)
        try:
            self._combo_locale.clear()
            self._combo_locale.addItem("全部", "All")
            for loc in locales:
                self._combo_locale.addItem(loc, loc)
            idx = self._combo_locale.findData(current_loc)
            self._combo_locale.setCurrentIndex(idx if idx >= 0 else 0)
        finally:
            self._combo_locale.blockSignals(False)

    def _voice_source_map(self) -> dict[str, str]:
        return {entry.id: entry.source for entry in self._voices}

    def _selected_item(self) -> dict[str, str] | None:
        row = self._table.currentRow()
        if 0 <= row < len(self._filtered):
            return self._filtered[row]
        return None

    def _refresh_table(self) -> None:
        selected = self._selected_item()
        selected_id = selected["id"] if selected else None

        locale_val = str(self._combo_locale.currentData() or "All")
        self._filtered = filter_edge_catalog(
            self._catalog,
            query=self._edit_search.text(),
            locale=locale_val,
        )
        source_map = self._voice_source_map()

        self._table.setRowCount(len(self._filtered))
        reselect_row = -1
        for row, item in enumerate(self._filtered):
            source = source_map.get(item["id"])
            status = "預設" if source == "default" else ("已新增" if source == "local" else "")
            values = (
                item["label"],
                item["id"],
                item["locale"],
                item["gender"],
                status,
            )
            for col, text in enumerate(values):
                cell = QTableWidgetItem(text)
                if col == 4:
                    cell.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self._table.setItem(row, col, cell)
            if item["id"] == selected_id:
                reselect_row = row

        if reselect_row >= 0:
            self._table.selectRow(reselect_row)
            self._table.scrollToItem(self._table.item(reselect_row, 0))

        self._lbl_info.setText(
            f"顯示 {len(self._filtered)} / {len(self._catalog)} 種 Microsoft Edge 語音"
            f"（自訂新增語音會儲存至 {LOCAL_EDGE_VOICES_FILE}）。"
        )
        self._update_buttons()

    def _update_buttons(self) -> None:
        item = self._selected_item()
        if item is None:
            self._btn_preview.setEnabled(False)
            self._btn_add.setEnabled(False)
            self._btn_remove.setEnabled(False)
            return

        source = self._voice_source_map().get(item["id"])
        self._btn_preview.setEnabled(True)
        self._btn_add.setEnabled(source is None)
        self._btn_remove.setEnabled(source == "local")

    def _on_preview_clicked(self) -> None:
        item = self._selected_item()
        if item is None:
            return
        self._preview_req_id += 1
        req_id = self._preview_req_id
        label = item["label"]
        self._lbl_info.setText(f"正在連線試聽 {label}...")
        self._worker.submit_preview_edge_voice(
            voice_id=item["id"],
            locale=item["locale"],
            tts_settings=self._tts_settings_provider(),
            on_started=lambda r=req_id, lbl=label: self._bridge.preview_started.emit(
                r, lbl
            ),
            on_finished=lambda r=req_id, lbl=label: self._bridge.preview_finished.emit(
                r, lbl
            ),
            on_error=lambda err, r=req_id: self._bridge.preview_error.emit(r, err),
        )

    def _handle_preview_started(self, req_id: int, label: str) -> None:
        if self._closed or req_id != self._preview_req_id:
            return
        self._lbl_info.setText(f"正在播放試聽：{label}")

    def _handle_preview_finished(self, req_id: int, label: str) -> None:
        if self._closed or req_id != self._preview_req_id:
            return
        self._lbl_info.setText(f"試聽完成：{label}")

    def _handle_preview_error(self, req_id: int, error_message: str) -> None:
        if self._closed or req_id != self._preview_req_id:
            return
        self._lbl_info.setText(f"試聽失敗：{error_message}")
        QMessageBox.warning(self, "試聽失敗", f"無法試聽此語音：\n{error_message}")

    def _on_add_clicked(self) -> None:
        item = self._selected_item()
        if item is None:
            return
        if item["id"] in self._voice_source_map():
            return
        updated = add_local_edge_voice(self._config_dir, item["label"], item["id"])
        self._voices = updated
        self._on_voices_changed(updated, item["id"])
        self._refresh_table()
        self._lbl_info.setText(f"已新增語音「{item['label']}」至 {LOCAL_EDGE_VOICES_FILE}。")

    def _on_remove_clicked(self) -> None:
        item = self._selected_item()
        if item is None:
            return
        if self._voice_source_map().get(item["id"]) != "local":
            return
        updated = remove_local_edge_voice(self._config_dir, item["id"])
        self._voices = updated
        self._on_voices_changed(updated, None)
        self._refresh_table()
        self._lbl_info.setText(f"已從 {LOCAL_EDGE_VOICES_FILE} 移除「{item['label']}」。")

    def _cleanup_on_exit(self) -> None:
        if not self._closed:
            self._closed = True
            self._preview_req_id += 1
            self._worker.stop_speaking()

    def done(self, result: int) -> None:
        self._cleanup_on_exit()
        super().done(result)

    def closeEvent(self, event: QCloseEvent) -> None:
        self._cleanup_on_exit()
        super().closeEvent(event)
