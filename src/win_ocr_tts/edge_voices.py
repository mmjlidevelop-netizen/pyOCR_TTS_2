"""Microsoft Edge Neural TTS voice list persistence and online catalog discovery."""

from __future__ import annotations

import inspect
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

LOCAL_EDGE_VOICES_FILE = "edge_voices.local.json"

DEFAULT_EDGE_VOICES: list[tuple[str, str]] = [
    ("Microsoft 晓晓 Online (Natural) - Chinese (Mainland)", "zh-CN-XiaoxiaoNeural"),
    ("Microsoft 云希 Online (Natural) - Chinese (Mainland)", "zh-CN-YunxiNeural"),
    ("Microsoft 云扬 Online (Natural) - Chinese (Mainland)", "zh-CN-YunyangNeural"),
    ("Microsoft 晓伊 Online (Natural) - Chinese (Mainland)", "zh-CN-XiaoyiNeural"),
    ("Microsoft 曉臻 Online (Natural) - Chinese (Taiwan)", "zh-TW-HsiaoChenNeural"),
    ("Microsoft 雲哲 Online (Natural) - Chinese (Taiwan)", "zh-TW-YunJheNeural"),
    ("Microsoft 曉雨 Online (Natural) - Chinese (Taiwan)", "zh-TW-HsiaoYuNeural"),
    ("Microsoft Jenny Online (Natural) - English (United States)", "en-US-JennyNeural"),
    ("Microsoft Nanami Online (Natural) - Japanese (Japan)", "ja-JP-NanamiNeural"),
]

_LOCALE_SAMPLES: dict[str, str] = {
    "zh-TW": "你好，這是一段語音試聽範例，歡迎使用語音朗讀工具。",
    "zh-HK": "你好，呢段係語音試聽示範，歡迎使用語音朗讀工具。",
    "zh": "你好！这是一段语音试听示例，欢迎使用微软神经语音朗读工具。",
    "en": "Hello! This is a quick voice preview sample for the TTS reader.",
    "ja": "こんにちは。これは音声プレビューのサンプルです。",
    "ko": "안녕하세요. 음성 미리듣기 샘플입니다.",
    "fr": "Bonjour ! Ceci est un aperçu vocal pour tester cette voix.",
    "de": "Hallo! Dies ist eine kurze Sprachvorschau zum Testen dieser Stimme.",
    "es": "¡Hola! Esta es una breve muestra de voz para probar la lectura.",
}


@dataclass(frozen=True)
class EdgeVoiceEntry:
    """A configured Microsoft Edge Neural voice shown in the TTS dropdown."""

    label: str
    id: str
    source: Literal["default", "local"] = "default"


def _parse_voice_file(
    path: Path, source: Literal["default", "local"]
) -> tuple[list[EdgeVoiceEntry], str | None]:
    if not path.exists():
        return [], None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [], f"無法讀取 {path.name}：{exc}"

    if not isinstance(raw, list):
        return [], f"{path.name} 格式不正確（根層必須為 JSON 陣列）。"

    entries: list[EdgeVoiceEntry] = []
    skipped = 0
    for item in raw:
        if not isinstance(item, dict):
            skipped += 1
            continue
        label = item.get("label")
        voice_id = item.get("id")
        if (
            isinstance(label, str)
            and isinstance(voice_id, str)
            and label.strip()
            and voice_id.strip()
        ):
            entries.append(
                EdgeVoiceEntry(label=label.strip(), id=voice_id.strip(), source=source)
            )
        else:
            skipped += 1

    warning = f"{path.name} 略過了 {skipped} 筆無效語音項目。" if skipped else None
    return entries, warning


def _deduplicate_and_disambiguate(entries: list[EdgeVoiceEntry]) -> list[EdgeVoiceEntry]:
    seen_ids: set[str] = set()
    unique: list[EdgeVoiceEntry] = []
    for entry in entries:
        if entry.id not in seen_ids:
            seen_ids.add(entry.id)
            unique.append(entry)

    label_counts: dict[str, int] = {}
    for entry in unique:
        label_counts[entry.label] = label_counts.get(entry.label, 0) + 1

    result: list[EdgeVoiceEntry] = []
    for entry in unique:
        if label_counts[entry.label] > 1:
            result.append(
                EdgeVoiceEntry(
                    label=f"{entry.label} ({entry.id})",
                    id=entry.id,
                    source=entry.source,
                )
            )
        else:
            result.append(entry)
    return result


def load_edge_voices(
    config_dir: Path,
    default_voices: list[tuple[str, str]] | None = None,
) -> tuple[list[EdgeVoiceEntry], str | None]:
    """Load built-in default Edge voices merged with optional edge_voices.local.json."""
    defaults_src = default_voices if default_voices is not None else DEFAULT_EDGE_VOICES
    defaults = [
        EdgeVoiceEntry(label=label, id=vid, source="default")
        for label, vid in defaults_src
    ]
    local_path = config_dir / LOCAL_EDGE_VOICES_FILE
    locals_, local_warn = _parse_voice_file(local_path, source="local")
    merged = _deduplicate_and_disambiguate(defaults + locals_)
    return merged, local_warn


def _write_local_edge_voices(config_dir: Path, entries: list[EdgeVoiceEntry]) -> None:
    config_dir.mkdir(parents=True, exist_ok=True)
    local_path = config_dir / LOCAL_EDGE_VOICES_FILE
    payload = [{"label": e.label, "id": e.id} for e in entries]
    tmp_path = local_path.with_suffix(".json.tmp")
    tmp_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp_path, local_path)


def add_local_edge_voice(
    config_dir: Path, label: str, voice_id: str
) -> list[EdgeVoiceEntry]:
    """Add a voice to edge_voices.local.json (if not already present) and return merged list."""
    clean_label = label.strip()
    clean_id = voice_id.strip()
    if not clean_label or not clean_id:
        raise ValueError("語音名稱與語音 ID 不可為空。")

    existing_merged, _ = load_edge_voices(config_dir)
    if any(e.id == clean_id for e in existing_merged):
        return existing_merged

    local_entries, _ = _parse_voice_file(
        config_dir / LOCAL_EDGE_VOICES_FILE, source="local"
    )
    local_entries.append(
        EdgeVoiceEntry(label=clean_label, id=clean_id, source="local")
    )
    _write_local_edge_voices(config_dir, local_entries)
    updated, _ = load_edge_voices(config_dir)
    return updated


def remove_local_edge_voice(config_dir: Path, voice_id: str) -> list[EdgeVoiceEntry]:
    """Remove a user-added voice from edge_voices.local.json and return merged list."""
    local_entries, _ = _parse_voice_file(
        config_dir / LOCAL_EDGE_VOICES_FILE, source="local"
    )
    remaining = [e for e in local_entries if e.id != voice_id]
    if len(remaining) != len(local_entries):
        _write_local_edge_voices(config_dir, remaining)
    updated, _ = load_edge_voices(config_dir)
    return updated


def _import_edge_tts() -> Any:
    try:
        import edge_tts
    except ImportError as exc:
        raise RuntimeError(
            "找不到 edge-tts 套件，請先執行 `pip install -e .` 安裝依賴。"
        ) from exc
    return edge_tts


async def fetch_edge_voice_catalog(
    connector: Any | None = None,
    edge_tts_module: Any | None = None,
) -> list[dict[str, str]]:
    """Fetch all non-deprecated Microsoft Edge Neural voices via edge-tts."""
    mod = edge_tts_module or _import_edge_tts()
    list_fn = mod.list_voices

    kwargs: dict[str, Any] = {}
    if connector is not None:
        try:
            sig = inspect.signature(list_fn)
            if "connector" in sig.parameters:
                kwargs["connector"] = connector
        except (TypeError, ValueError):
            pass

    raw_voices: list[Any] = await list_fn(**kwargs)
    catalog: list[dict[str, str]] = []
    for v in raw_voices:
        if v.get("Status") == "Deprecated":
            continue
        short_name = str(v.get("ShortName", "")).strip()
        friendly_name = str(v.get("FriendlyName", "") or short_name).strip()
        locale = str(v.get("Locale", "")).strip()
        gender = str(v.get("Gender", "")).strip()
        if not short_name:
            continue
        catalog.append(
            {
                "label": friendly_name,
                "id": short_name,
                "locale": locale,
                "gender": gender,
            }
        )
    catalog.sort(key=lambda item: (item["locale"].lower(), item["label"].lower()))
    return catalog


def filter_edge_catalog(
    catalog: list[dict[str, str]],
    query: str = "",
    locale: str = "All",
) -> list[dict[str, str]]:
    """Filter fetched Edge voice catalog entries by search query and locale."""
    q = query.strip().lower()
    loc = locale.strip()
    filtered: list[dict[str, str]] = []
    for item in catalog:
        if loc and loc not in ("All", "全部") and item.get("locale", "") != loc:
            continue
        if q:
            haystack = " ".join(
                (
                    item.get("label", ""),
                    item.get("id", ""),
                    item.get("locale", ""),
                    item.get("gender", ""),
                )
            ).lower()
            if q not in haystack:
                continue
        filtered.append(item)
    return filtered


def preview_sample_for_locale(locale: str) -> str:
    """Return a short localized sample sentence for previewing an Edge voice."""
    if locale in _LOCALE_SAMPLES:
        return _LOCALE_SAMPLES[locale]
    prefix = locale.split("-", 1)[0].lower() if locale else ""
    if prefix in _LOCALE_SAMPLES:
        return _LOCALE_SAMPLES[prefix]
    return _LOCALE_SAMPLES["en"]
