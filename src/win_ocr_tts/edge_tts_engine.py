"""Ultra-low-latency Microsoft Edge Neural TTS streaming engine.

Fastest path (Windows 11 native, zero external audio libraries):
- Persistent pre-connected Edge TTS WebSocket with background keepalive (0 ms handshake).
- True frame-by-frame progressive streaming: decodes each incoming 720-byte MP3 frame via
  Windows built-in msacm32.dll (< 1 ms) and writes PCM straight to pre-opened winmm.dll
  waveOut (+2 ms), starting audio within ~150-300 ms without waiting for turn.end.
- Conservative leading digital-silence trim on opening frames.
- In-memory raw MP3 cache for instant replay (< 10 ms) and instant Save MP3 (< 5 ms).

Fallback path (or when mock WinRT/edge-tts modules are injected in unit tests):
- Concurrent 3-way prefetching + WinRT MediaPlayer playback via InMemoryRandomAccessStream.
"""

from __future__ import annotations

import asyncio
import inspect
import os
import re
import sys
import threading
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from .config import DEFAULT_EDGE_VOICE_ID, TtsSettings
from .edge_voices import preview_sample_for_locale
from .streaming_audio import (
    LeadingSilenceTrimmer,
    StreamingMp3Decoder,
    WaveOutStreamPlayer,
    is_native_streaming_available,
)

# Chunk sizes for fallback buffered mode (short opening chunk for faster TTFA)
FIRST_CHUNK_MAX_CHARS = 35
FIRST_CHUNK_EARLY_FLUSH_CHARS = 12
NEXT_CHUNK_MAX_CHARS = 120
# Chunk size for true frame-by-frame progressive streaming (keeps whole sentences intact!)
STREAM_CHUNK_MAX_CHARS = 200
PREFETCH_CONCURRENCY = 3
READY_QUEUE_MAXSIZE = 6
WS_KEEPALIVE_INTERVAL_SEC = 20.0

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？!?；;…])\s*")
_CLAUSE_SPLIT_RE = re.compile(r"(?<=[，、,：:])\s*")
_SPEAKABLE_RE = re.compile(r"[\w\u4e00-\u9fff]")


def rate_to_edge_str(rate: float) -> str:
    """Convert TtsSettings rate multiplier (0.5..3.0) to edge-tts percentage string."""
    pct = max(-50, min(200, int(round((float(rate) - 1.0) * 100))))
    return f"{pct:+d}%"


def pitch_to_edge_str(pitch: float) -> str:
    """Convert TtsSettings pitch multiplier (0.5..2.0) to edge-tts Hz offset string."""
    hz = max(-50, min(50, int(round((float(pitch) - 1.0) * 50))))
    return f"{hz:+d}Hz"


def _split_long_piece(piece: str, max_chars: int) -> list[str]:
    """Split a long sentence along clause punctuation, spaces, or hard boundaries."""
    piece = piece.strip()
    if len(piece) <= max_chars:
        return [piece] if piece else []

    clauses = [c.strip() for c in _CLAUSE_SPLIT_RE.split(piece) if c.strip()]
    results: list[str] = []
    current = ""

    for clause in clauses:
        if len(clause) > max_chars:
            if current:
                results.append(current)
                current = ""
            remaining = clause
            while len(remaining) > max_chars:
                cut = remaining.rfind(" ", max_chars // 2, max_chars + 1)
                if cut == -1:
                    cut = max_chars
                part = remaining[:cut].strip()
                if part:
                    results.append(part)
                remaining = remaining[cut:].strip()
            if remaining:
                current = remaining
        elif not current:
            current = clause
        elif len(current) + len(clause) <= max_chars:
            current = f"{current}{clause}"
        else:
            results.append(current)
            current = clause

    if current:
        results.append(current)
    return results


def _join_adjacent(left: str, right: str) -> str:
    if left and right and left[-1].isascii() and right[0].isascii():
        return f"{left} {right}"
    return f"{left}{right}"


def split_text_for_streaming(
    text: str,
    first_max_chars: int = FIRST_CHUNK_MAX_CHARS,
    next_max_chars: int = NEXT_CHUNK_MAX_CHARS,
    early_flush_first: bool = True,
) -> list[str]:
    """Split text into speakable sentence-aligned chunks."""
    paragraphs = [p.strip() for p in re.split(r"\n+", (text or "").strip()) if p.strip()]
    raw_sentences: list[str] = []
    for para in paragraphs:
        for sentence in _SENTENCE_SPLIT_RE.split(para):
            sentence = sentence.strip()
            if sentence and _SPEAKABLE_RE.search(sentence):
                raw_sentences.append(sentence)

    if not raw_sentences:
        return []

    chunks: list[str] = []
    current = ""

    for sentence in raw_sentences:
        limit = first_max_chars if not chunks else next_max_chars

        if not chunks and not current and len(sentence) > first_max_chars:
            parts = _split_long_piece(sentence, first_max_chars)
            if parts:
                chunks.append(parts[0])
                remainder = "".join(parts[1:]).strip()
                if remainder:
                    for sub in _split_long_piece(remainder, next_max_chars):
                        if not current:
                            current = sub
                        elif len(current) + len(sub) <= next_max_chars:
                            current = _join_adjacent(current, sub)
                        else:
                            chunks.append(current)
                            current = sub
            continue

        if len(sentence) > limit:
            if current:
                chunks.append(current)
                current = ""
            sub_limit = first_max_chars if not chunks else next_max_chars
            for sub in _split_long_piece(sentence, sub_limit):
                if not chunks:
                    chunks.append(sub)
                elif not current:
                    current = sub
                elif len(current) + len(sub) <= next_max_chars:
                    current = _join_adjacent(current, sub)
                else:
                    chunks.append(current)
                    current = sub
            continue

        if not current:
            current = sentence
            if (
                early_flush_first
                and not chunks
                and len(current) >= FIRST_CHUNK_EARLY_FLUSH_CHARS
            ):
                chunks.append(current)
                current = ""
        elif len(current) + len(sentence) <= limit:
            current = _join_adjacent(current, sentence)
            if (
                early_flush_first
                and not chunks
                and len(current) >= FIRST_CHUNK_EARLY_FLUSH_CHARS
            ):
                chunks.append(current)
                current = ""
        else:
            chunks.append(current)
            current = sentence

    if current:
        chunks.append(current)

    return [c for c in chunks if _SPEAKABLE_RE.search(c)]


def _import_edge_tts() -> Any:
    try:
        import edge_tts
    except ImportError as exc:
        raise RuntimeError(
            "找不到 edge-tts 套件，請先執行 `pip install -e .` 安裝依賴。"
        ) from exc
    return edge_tts


def _import_winrt_playback() -> dict[str, Any]:
    """Lazily import WinRT playback and in-memory stream classes."""
    if sys.platform != "win32":
        raise RuntimeError("WinRT MediaPlayer 僅支援在 Windows 10/11 上執行。")
    try:
        from winrt.windows.media.core import MediaSource
        from winrt.windows.media.playback import (
            MediaPlayer,
            MediaPlayerAudioCategory,
        )
        from winrt.windows.storage.streams import (
            DataWriter,
            InMemoryRandomAccessStream,
        )
    except ImportError as exc:
        raise RuntimeError(
            "找不到 PyWinRT 播放套件，請先執行 `pip install -e .` 安裝依賴。"
        ) from exc

    return {
        "MediaSource": MediaSource,
        "MediaPlayer": MediaPlayer,
        "MediaPlayerAudioCategory": MediaPlayerAudioCategory,
        "DataWriter": DataWriter,
        "InMemoryRandomAccessStream": InMemoryRandomAccessStream,
    }


async def synthesize_edge_bytes(
    text: str,
    voice: str,
    rate: str = "+0%",
    pitch: str = "+0Hz",
    connector: Any | None = None,
    edge_tts_module: Any | None = None,
) -> bytes:
    """Synthesize a chunk of text with edge-tts and return raw MP3 bytes."""
    mod = edge_tts_module or _import_edge_tts()
    comm_cls = mod.Communicate

    kwargs: dict[str, Any] = {
        "text": text,
        "voice": voice,
        "rate": rate,
        "pitch": pitch,
    }
    if connector is not None:
        try:
            sig = inspect.signature(comm_cls)
            if "connector" in sig.parameters:
                kwargs["connector"] = connector
        except (TypeError, ValueError):
            kwargs["connector"] = connector

    try:
        communicate = comm_cls(**kwargs)
        buf = bytearray()
        async for chunk in communicate.stream():
            if chunk.get("type") == "audio":
                buf.extend(chunk["data"])
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        raise RuntimeError(
            f"Microsoft Edge TTS 合成失敗（請確認網路連線正常）：{exc}"
        ) from exc

    if not buf:
        raise RuntimeError(
            "Microsoft Edge TTS 未回傳音訊資料（請確認網路連線或更換語音）。"
        )
    return bytes(buf)


async def _build_mp3_media_source_async(
    mp3_bytes: bytes,
    mods: dict[str, Any],
) -> tuple[Any, Any]:
    """Write MP3 bytes into a WinRT InMemoryRandomAccessStream and create a MediaSource."""
    mem_stream_cls = mods["InMemoryRandomAccessStream"]
    data_writer_cls = mods["DataWriter"]
    media_source_cls = mods["MediaSource"]

    stream = mem_stream_cls()
    writer = data_writer_cls(stream)
    writer.write_bytes(mp3_bytes)
    await writer.store_async()
    await writer.flush_async()
    writer.detach_stream()
    stream.seek(0)
    source = media_source_cls.create_from_stream(stream, "audio/mpeg")
    return stream, source


def _safe_close(obj: Any) -> None:
    if obj is None:
        return
    try:
        if hasattr(obj, "close"):
            obj.close()
    except Exception:
        pass


class _PersistentEdgeWsClient:
    """Maintains a pre-connected, reusable Edge TTS WebSocket with automatic recovery.

    Eliminates the 150-400 ms TCP+TLS+WebSocket handshake on every OCR utterance and
    streams raw MP3 binary frames immediately as Microsoft sends them.
    """

    def __init__(self, connector_provider: Callable[[], Any | None]) -> None:
        self._connector_provider = connector_provider
        self._session: Any = None
        self._session_loop: asyncio.AbstractEventLoop | None = None
        self._standby_ws: Any = None
        self._in_use = False
        self._connect_lock: asyncio.Lock | None = None
        self._keepalive_task: asyncio.Task[None] | None = None
        self._closing = False

    def _get_lock(self) -> asyncio.Lock:
        if self._connect_lock is None:
            self._connect_lock = asyncio.Lock()
        return self._connect_lock

    def _ensure_session(self) -> Any:
        import aiohttp

        loop = asyncio.get_running_loop()
        if (
            self._session is not None
            and not self._session.closed
            and self._session_loop is loop
        ):
            return self._session
        connector = self._connector_provider()
        timeout = aiohttp.ClientTimeout(
            total=None, connect=None, sock_connect=10, sock_read=30
        )
        self._session = aiohttp.ClientSession(
            connector=connector,
            connector_owner=connector is None,
            trust_env=True,
            timeout=timeout,
        )
        self._session_loop = loop
        return self._session

    async def _open_fresh_ws(self) -> Any:
        import aiohttp
        from edge_tts.constants import SEC_MS_GEC_VERSION, WSS_HEADERS, WSS_URL
        from edge_tts.drm import DRM
        from edge_tts.network import SSL_CTX, ws_receive_timeout
        from edge_tts.protocol import connect_id, date_to_string

        session = self._ensure_session()
        drm_retried = False
        while True:
            url = (
                f"{WSS_URL}&ConnectionId={connect_id()}"
                f"&Sec-MS-GEC={DRM.generate_sec_ms_gec()}"
                f"&Sec-MS-GEC-Version={SEC_MS_GEC_VERSION}"
            )
            try:
                ws = await session.ws_connect(
                    url,
                    compress=15,
                    headers=DRM.headers_with_muid(WSS_HEADERS),
                    ssl=SSL_CTX,
                    **ws_receive_timeout(30),
                )
            except aiohttp.ClientResponseError as exc:
                if exc.status == 403 and not drm_retried:
                    DRM.handle_client_response_error(exc)
                    drm_retried = True
                    continue
                raise

            # Configure MP3 output once with metadata disabled for lowest overhead
            await ws.send_str(
                f"X-Timestamp:{date_to_string()}\r\n"
                "Content-Type:application/json; charset=utf-8\r\n"
                "Path:speech.config\r\n\r\n"
                '{"context":{"synthesis":{"audio":{"metadataoptions":{'
                '"sentenceBoundaryEnabled":"false","wordBoundaryEnabled":"false"'
                '},"outputFormat":"audio-24khz-48kbitrate-mono-mp3"}}}}\r\n'
            )
            return ws

    async def ensure_standby_async(self) -> None:
        """Ensure a pre-connected standby WebSocket is ready in the background."""
        if self._closing or self._in_use:
            return
        async with self._get_lock():
            if self._closing or self._in_use:
                return
            if self._standby_ws is not None and not self._standby_ws.closed:
                return
            try:
                self._standby_ws = await self._open_fresh_ws()
            except Exception:
                self._standby_ws = None

        if self._keepalive_task is None or self._keepalive_task.done():
            self._keepalive_task = asyncio.create_task(self._keepalive_loop())

    async def _keepalive_loop(self) -> None:
        try:
            while not self._closing:
                await asyncio.sleep(WS_KEEPALIVE_INTERVAL_SEC)
                if self._closing or self._in_use:
                    continue
                ws = self._standby_ws
                if ws is None or ws.closed:
                    await self.ensure_standby_async()
                    continue
                try:
                    await ws.ping()
                except Exception:
                    try:
                        await ws.close()
                    except Exception:
                        pass
                    if self._standby_ws is ws:
                        self._standby_ws = None
                    await self.ensure_standby_async()
        except asyncio.CancelledError:
            return

    async def _acquire_ws(self) -> tuple[Any, bool]:
        """Acquire the pre-connected standby WS if alive, else open a fresh one."""
        async with self._get_lock():
            ws = self._standby_ws
            self._standby_ws = None
            if ws is not None and not ws.closed:
                return ws, True
        return await self._open_fresh_ws(), False

    async def _release_ws(self, ws: Any, reusable: bool) -> None:
        if ws is None:
            return
        if reusable and not self._closing and not ws.closed:
            async with self._get_lock():
                if self._standby_ws is None and not self._closing:
                    self._standby_ws = ws
                    return
        try:
            await ws.close()
        except Exception:
            pass
        if not self._closing:
            # Re-warm a fresh standby WS immediately after an interrupted/closed turn
            asyncio.create_task(self.ensure_standby_async())

    async def stream_turn_audio(
        self,
        text: str,
        voice: str,
        rate: str,
        pitch: str,
        cancel_event: asyncio.Event | None = None,
    ) -> AsyncIterator[bytes]:
        """Send one SSML turn and yield raw MP3 binary frames immediately as they arrive."""
        import aiohttp
        from edge_tts.config import TTSConfig
        from edge_tts.protocol import (
            connect_id,
            date_to_string,
            get_headers_and_data,
            mkssml,
            ssml_headers_plus_data,
        )
        from edge_tts.text import remove_incompatible_characters

        cleaned = xml_escape(remove_incompatible_characters(text))
        tts_cfg = TTSConfig(voice, rate, "+0%", pitch, "SentenceBoundary")
        ssml_body = mkssml(tts_cfg, cleaned.encode("utf-8"))

        self._in_use = True
        try:
            for attempt in range(2):
                ws: Any = None
                was_reused = False
                audio_yielded = False
                turn_ended = False
                reusable = False
                try:
                    ws, was_reused = await self._acquire_ws()
                    if cancel_event is not None and cancel_event.is_set():
                        reusable = True
                        return

                    payload = ssml_headers_plus_data(
                        connect_id(), date_to_string(), ssml_body
                    )
                    await ws.send_str(payload)

                    while True:
                        if cancel_event is not None and cancel_event.is_set():
                            return

                        recv_task = asyncio.create_task(ws.receive())
                        if cancel_event is not None:
                            cancel_task = asyncio.create_task(cancel_event.wait())
                            done, pending = await asyncio.wait(
                                {recv_task, cancel_task},
                                return_when=asyncio.FIRST_COMPLETED,
                            )
                            for p in pending:
                                p.cancel()
                            if pending:
                                await asyncio.gather(*pending, return_exceptions=True)
                            if cancel_event.is_set():
                                return
                            msg = recv_task.result()
                        else:
                            msg = await recv_task

                        if msg.type == aiohttp.WSMsgType.TEXT:
                            encoded = msg.data.encode("utf-8")
                            params, _ = get_headers_and_data(
                                encoded, encoded.find(b"\r\n\r\n")
                            )
                            if params.get(b"Path") == b"turn.end":
                                turn_ended = True
                                reusable = True
                                break
                        elif msg.type == aiohttp.WSMsgType.BINARY:
                            if len(msg.data) < 2:
                                continue
                            header_len = int.from_bytes(msg.data[:2], "big")
                            if header_len > len(msg.data):
                                continue
                            params, data = get_headers_and_data(msg.data, header_len)
                            if params.get(b"Path") == b"audio" and data:
                                audio_yielded = True
                                yield data
                        elif msg.type in (
                            aiohttp.WSMsgType.CLOSE,
                            aiohttp.WSMsgType.CLOSING,
                            aiohttp.WSMsgType.CLOSED,
                        ):
                            break
                        elif msg.type == aiohttp.WSMsgType.ERROR:
                            raise RuntimeError(f"WebSocket 錯誤: {msg.data}")

                    if turn_ended and audio_yielded:
                        return

                    # If a pre-connected standby WS died before sending any audio,
                    # transparently reconnect and retry once.
                    if not audio_yielded and attempt == 0:
                        continue

                    if not audio_yielded:
                        raise RuntimeError(
                            "Microsoft Edge TTS 未回傳音訊資料（請確認網路連線或更換語音）。"
                        )
                    return
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    if not audio_yielded and was_reused and attempt == 0:
                        continue
                    if isinstance(exc, RuntimeError) and "Edge TTS" in str(exc):
                        raise
                    raise RuntimeError(
                        f"Microsoft Edge TTS 合成失敗（請確認網路連線正常）：{exc}"
                    ) from exc
                finally:
                    if ws is not None:
                        await self._release_ws(ws, reusable=reusable)
        finally:
            self._in_use = False

    async def close_async(self) -> None:
        self._closing = True
        if self._keepalive_task is not None and not self._keepalive_task.done():
            self._keepalive_task.cancel()
            await asyncio.gather(self._keepalive_task, return_exceptions=True)
        self._keepalive_task = None

        ws = self._standby_ws
        self._standby_ws = None
        if ws is not None:
            try:
                await ws.close()
            except Exception:
                pass

        session = self._session
        self._session = None
        self._session_loop = None
        if session is not None and not session.closed:
            try:
                await session.close()
            except Exception:
                pass


class EdgeTtsPlayer:
    """Thread-safe, interruptible, ultra-low-latency Microsoft Edge Neural TTS player."""

    def __init__(
        self,
        winrt_modules: dict[str, Any] | None = None,
        edge_tts_module: Any | None = None,
        pcm_player: Any | None = None,
        mp3_decoder_factory: Callable[[], Any] | None = None,
        stream_turn_fn: Callable[..., AsyncIterator[bytes]] | None = None,
    ) -> None:
        self._winrt_modules = winrt_modules
        self._edge_tts_module = edge_tts_module
        self._injected_pcm_player = pcm_player
        self._mp3_decoder_factory = mp3_decoder_factory
        self._injected_stream_turn_fn = stream_turn_fn

        self._lock = threading.Lock()
        self._media_player: Any = None
        self._wave_player: Any = pcm_player
        self._connector: Any = None
        self._connector_loop: asyncio.AbstractEventLoop | None = None
        self._ws_client = _PersistentEdgeWsClient(self._get_connector)

        self._playback_seq = 0
        self._active_event: asyncio.Event | None = None
        self._active_cancel_event: asyncio.Event | None = None
        self._active_loop: asyncio.AbstractEventLoop | None = None
        self._active_producer_task: asyncio.Task[None] | None = None
        self._using_wave_now = False
        self._stopped_flag = False
        self._speaking = False
        self._paused = False

        # In-memory raw MP3 cache for instant replay & instant MP3 export
        self._cache_key: tuple[str, str, str, str] | None = None
        self._cached_chunks: list[bytes] = []
        self._cache_complete = False

    def _should_use_native_streaming(self) -> bool:
        if self._injected_pcm_player is not None or self._injected_stream_turn_fn is not None:
            return True
        if self._edge_tts_module is not None or self._winrt_modules is not None:
            return False
        return is_native_streaming_available()

    @property
    def is_speaking(self) -> bool:
        with self._lock:
            return self._speaking

    @property
    def is_paused(self) -> bool:
        with self._lock:
            return self._speaking and self._paused

    def _get_connector(self) -> Any | None:
        """Lazily create a persistent aiohttp.TCPConnector bound to the current loop."""
        loop = asyncio.get_running_loop()
        if (
            self._connector is not None
            and not getattr(self._connector, "closed", False)
            and self._connector_loop is loop
        ):
            return self._connector

        try:
            import aiohttp
        except ImportError:
            return None

        self._connector = aiohttp.TCPConnector(
            limit=PREFETCH_CONCURRENCY + 2,
            keepalive_timeout=60,
            ttl_dns_cache=300,
        )
        self._connector_loop = loop
        return self._connector

    def get_shared_connector(self) -> Any | None:
        """Return the persistent TCPConnector for voice catalog requests too."""
        return self._get_connector()

    def _ensure_wave_player(self) -> Any:
        with self._lock:
            player = self._wave_player
        if player is not None:
            player.ensure_open()
            return player
        player = WaveOutStreamPlayer()
        player.ensure_open()
        with self._lock:
            if self._wave_player is None:
                self._wave_player = player
            else:
                player.close()
                player = self._wave_player
        return player

    def _ensure_media_player(self, mods: dict[str, Any]) -> Any:
        with self._lock:
            player = self._media_player
        if player is not None:
            return player

        media_player_cls = mods["MediaPlayer"]
        audio_category_enum = mods["MediaPlayerAudioCategory"]
        player = media_player_cls()
        if hasattr(player, "audio_category"):
            player.audio_category = audio_category_enum.SPEECH

        with self._lock:
            if self._media_player is None:
                self._media_player = player
            else:
                _safe_close(player)
                player = self._media_player
        return player

    async def warmup_async(self) -> None:
        """Pre-warm HTTP connector, standby Edge WebSocket, and audio output device."""
        try:
            self._get_connector()
        except Exception:
            pass

        if self._should_use_native_streaming():
            try:
                self._ensure_wave_player()
            except Exception:
                pass
            if self._injected_stream_turn_fn is None:
                # Pre-connect standby WebSocket in background so first capture has 0 ms handshake
                asyncio.create_task(self._ws_client.ensure_standby_async())
        else:
            try:
                mods = self._winrt_modules or _import_winrt_playback()
                self._ensure_media_player(mods)
            except Exception:
                pass

    async def close_async(self) -> None:
        """Close persistent WebSocket, HTTP connector, and audio players cleanly."""
        self.stop()
        await self._ws_client.close_async()

        connector = self._connector
        self._connector = None
        self._connector_loop = None
        if connector is not None and not getattr(connector, "closed", False):
            try:
                await connector.close()
            except Exception:
                pass

        with self._lock:
            wave_player = self._wave_player
            self._wave_player = None
            media_player = self._media_player
            self._media_player = None

        if wave_player is not None:
            _safe_close(wave_player)
        if media_player is not None:
            try:
                media_player.source = None
            except Exception:
                pass
            _safe_close(media_player)

    def pause(self) -> bool:
        """Pause active Edge TTS playback (safe to call from any thread)."""
        with self._lock:
            if not self._speaking or self._paused:
                return False
            use_wave = self._using_wave_now
            wave_player = self._wave_player
            media_player = self._media_player

        if use_wave and wave_player is not None:
            ok = wave_player.pause()
            if ok:
                with self._lock:
                    self._paused = True
            return ok

        if media_player is not None:
            try:
                media_player.pause()
                with self._lock:
                    self._paused = True
                return True
            except Exception:
                return False
        return False

    def resume(self) -> bool:
        """Resume paused Edge TTS playback (safe to call from any thread)."""
        with self._lock:
            if not self._speaking or not self._paused:
                return False
            use_wave = self._using_wave_now
            wave_player = self._wave_player
            media_player = self._media_player

        if use_wave and wave_player is not None:
            ok = wave_player.resume()
            if ok:
                with self._lock:
                    self._paused = False
            return ok

        if media_player is not None:
            try:
                media_player.play()
                with self._lock:
                    self._paused = False
                return True
            except Exception:
                return False
        return False

    def stop(self) -> None:
        """Immediately stop playback and cancel any in-flight Edge TTS stream tasks."""
        with self._lock:
            was_speaking = self._speaking
            use_wave = self._using_wave_now
            self._stopped_flag = True
            self._playback_seq += 1
            self._speaking = False
            self._paused = False
            wave_player = self._wave_player
            media_player = self._media_player
            event = self._active_event
            cancel_event = self._active_cancel_event
            loop = self._active_loop
            producer = self._active_producer_task

        if was_speaking:
            if use_wave and wave_player is not None:
                try:
                    wave_player.stop()
                except Exception:
                    pass
            elif media_player is not None:
                try:
                    media_player.pause()
                    media_player.source = None
                except Exception:
                    pass

        if loop is not None:
            if cancel_event is not None:
                try:
                    loop.call_soon_threadsafe(cancel_event.set)
                except RuntimeError:
                    pass
            if event is not None:
                try:
                    loop.call_soon_threadsafe(event.set)
                except RuntimeError:
                    pass
            if producer is not None:
                try:
                    loop.call_soon_threadsafe(producer.cancel)
                except RuntimeError:
                    pass

    def get_cached_mp3_bytes(self, text: str, settings: TtsSettings) -> bytes | None:
        """Return concatenated cached MP3 bytes if exact text/voice/rate/pitch is cached."""
        content = (text or "").strip()
        if not content:
            return None
        cfg = settings.normalized()
        key = (
            content,
            cfg.edge_voice_id or DEFAULT_EDGE_VOICE_ID,
            rate_to_edge_str(cfg.rate),
            pitch_to_edge_str(cfg.pitch),
        )
        with self._lock:
            if self._cache_key == key and self._cache_complete and self._cached_chunks:
                return b"".join(self._cached_chunks)
        return None

    async def _speak_native_streaming_async(
        self,
        content: str,
        voice_id: str,
        rate_str: str,
        pitch_str: str,
        volume: float,
        cache_key: tuple[str, str, str, str] | None,
        on_status: Callable[[str], None] | None,
    ) -> None:
        """True frame-by-frame progressive streaming via standby WS + msacm32 + winmm waveOut."""
        chunks = split_text_for_streaming(
            content,
            first_max_chars=STREAM_CHUNK_MAX_CHARS,
            next_max_chars=STREAM_CHUNK_MAX_CHARS,
            early_flush_first=False,
        )
        if not chunks:
            return

        wave_player = self._ensure_wave_player()
        wave_player.set_volume(volume)

        decoder_factory = self._mp3_decoder_factory or StreamingMp3Decoder
        stream_fn = self._injected_stream_turn_fn or self._ws_client.stream_turn_audio

        loop = asyncio.get_running_loop()
        cancel_event = asyncio.Event()
        with self._lock:
            self._stopped_flag = False
            self._active_cancel_event = cancel_event
            self._active_loop = loop
            self._using_wave_now = True
            self._speaking = True
            self._paused = False
            cache_hit = (
                cache_key is not None
                and self._cache_key == cache_key
                and self._cache_complete
                and bool(self._cached_chunks)
            )
            cached_copy = list(self._cached_chunks) if cache_hit else []

        try:
            # Instant replay from memory cache (< 10 ms)
            if cache_hit:
                if on_status:
                    on_status("正在朗讀...")
                for mp3_blob in cached_copy:
                    if cancel_event.is_set() or self._stopped_flag:
                        return
                    dec = decoder_factory()
                    trimmer = LeadingSilenceTrimmer()
                    try:
                        # Feed in 4KB slices for immediate first PCM frame output
                        for pos in range(0, len(mp3_blob), 4096):
                            if cancel_event.is_set() or self._stopped_flag:
                                return
                            pcm = dec.decode(mp3_blob[pos : pos + 4096], flush=False)
                            pcm = trimmer.process(pcm)
                            if pcm:
                                wave_player.write_pcm(pcm)
                        tail = trimmer.process(dec.decode(b"", flush=True))
                        if tail and not cancel_event.is_set():
                            wave_player.write_pcm(tail)
                    finally:
                        _safe_close(dec)
                await wave_player.drain_async(cancel_event)
                return

            # Live frame-by-frame progressive streaming!
            if on_status:
                on_status("正在連線 Microsoft Edge TTS...")

            total = len(chunks)
            collected_chunks: list[bytes] = []
            emitted_first_audio = False

            for idx, chunk_text in enumerate(chunks, start=1):
                if cancel_event.is_set() or self._stopped_flag:
                    return
                dec = decoder_factory()
                trimmer = LeadingSilenceTrimmer()
                chunk_mp3 = bytearray()
                try:
                    async for mp3_frame in stream_fn(
                        chunk_text,
                        voice_id,
                        rate_str,
                        pitch_str,
                        cancel_event,
                    ):
                        if cancel_event.is_set() or self._stopped_flag:
                            return
                        chunk_mp3.extend(mp3_frame)
                        pcm = dec.decode(mp3_frame, flush=False)
                        pcm = trimmer.process(pcm)
                        if pcm:
                            if not emitted_first_audio:
                                emitted_first_audio = True
                                if on_status:
                                    on_status(
                                        f"正在朗讀 ({idx}/{total})..."
                                        if total > 1
                                        else "正在朗讀..."
                                    )
                            wave_player.write_pcm(pcm)

                    if cancel_event.is_set() or self._stopped_flag:
                        return
                    tail = trimmer.process(dec.decode(b"", flush=True))
                    if tail:
                        if not emitted_first_audio:
                            emitted_first_audio = True
                            if on_status:
                                on_status(
                                    f"正在朗讀 ({idx}/{total})..."
                                    if total > 1
                                    else "正在朗讀..."
                                )
                        wave_player.write_pcm(tail)
                finally:
                    _safe_close(dec)

                if chunk_mp3:
                    collected_chunks.append(bytes(chunk_mp3))

            if (
                cache_key is not None
                and not cancel_event.is_set()
                and len(collected_chunks) == total
                and total > 0
            ):
                with self._lock:
                    self._cache_key = cache_key
                    self._cached_chunks = collected_chunks
                    self._cache_complete = True

            await wave_player.drain_async(cancel_event)
        finally:
            if cancel_event.is_set() or self._stopped_flag:
                try:
                    wave_player.stop()
                except Exception:
                    pass
            with self._lock:
                if self._active_cancel_event is cancel_event:
                    self._active_cancel_event = None
                    self._speaking = False
                    self._paused = False
                    self._using_wave_now = False

    async def _play_prepared_source_async(
        self,
        stream: Any,
        source: Any,
        volume: float,
        mods: dict[str, Any],
    ) -> None:
        """Play a pre-built WinRT MediaSource and await completion or interruption."""
        player = self._ensure_media_player(mods)
        loop = asyncio.get_running_loop()
        done_event = asyncio.Event()
        failure_error: list[str] = []

        with self._lock:
            if self._stopped_flag:
                _safe_close(stream)
                return
            self._playback_seq += 1
            my_seq = self._playback_seq
            self._active_event = done_event
            self._active_loop = loop
            self._using_wave_now = False
            self._speaking = True
            self._paused = False

        def _on_ended(_sender: Any, _args: Any) -> None:
            with self._lock:
                if my_seq != self._playback_seq:
                    return
            try:
                loop.call_soon_threadsafe(done_event.set)
            except RuntimeError:
                pass

        def _on_failed(_sender: Any, args: Any) -> None:
            with self._lock:
                if my_seq != self._playback_seq:
                    return
            msg = str(getattr(args, "error_message", "音訊播放失敗"))
            failure_error.append(msg)
            try:
                loop.call_soon_threadsafe(done_event.set)
            except RuntimeError:
                pass

        if hasattr(player, "volume"):
            player.volume = volume

        ended_token = player.add_media_ended(_on_ended)
        failed_token = (
            player.add_media_failed(_on_failed)
            if hasattr(player, "add_media_failed")
            else None
        )
        player.source = source

        try:
            player.play()
            await done_event.wait()
            if failure_error and not self._stopped_flag:
                raise RuntimeError(f"Edge 語音播放失敗：{failure_error[0]}")
        finally:
            with self._lock:
                if self._active_event is done_event:
                    self._active_event = None
            try:
                if hasattr(player, "remove_media_ended"):
                    player.remove_media_ended(ended_token)
                if failed_token is not None and hasattr(player, "remove_media_failed"):
                    player.remove_media_failed(failed_token)
                with self._lock:
                    if my_seq == self._playback_seq:
                        player.source = None
            except Exception:
                pass
            _safe_close(stream)

    async def speak_async(
        self,
        text: str,
        settings: TtsSettings,
        on_status: Callable[[str], None] | None = None,
    ) -> None:
        """Stream-synthesize and play text using Edge TTS with minimal TTFA."""
        content = (text or "").strip()
        if not content:
            return

        cfg = settings.normalized()
        if cfg.interrupt_previous:
            self.stop()

        voice_id = cfg.edge_voice_id or DEFAULT_EDGE_VOICE_ID
        rate_str = rate_to_edge_str(cfg.rate)
        pitch_str = pitch_to_edge_str(cfg.pitch)
        cache_key = (content, voice_id, rate_str, pitch_str)

        if self._should_use_native_streaming():
            await self._speak_native_streaming_async(
                content=content,
                voice_id=voice_id,
                rate_str=rate_str,
                pitch_str=pitch_str,
                volume=cfg.volume,
                cache_key=cache_key,
                on_status=on_status,
            )
            return

        # Fallback WinRT MediaPlayer prefetch pipeline
        chunks = split_text_for_streaming(content)
        if not chunks:
            return

        mods = self._winrt_modules or _import_winrt_playback()
        self._ensure_media_player(mods)

        loop = asyncio.get_running_loop()
        cancel_event = asyncio.Event()
        with self._lock:
            self._stopped_flag = False
            self._active_cancel_event = cancel_event
            self._active_loop = loop
            self._using_wave_now = False
            self._speaking = True
            self._paused = False
            cache_hit = (
                self._cache_key == cache_key
                and self._cache_complete
                and bool(self._cached_chunks)
            )
            cached_copy = list(self._cached_chunks) if cache_hit else []

        if cache_hit:
            total = len(cached_copy)
            try:
                for idx, mp3_bytes in enumerate(cached_copy, start=1):
                    if cancel_event.is_set() or self._stopped_flag:
                        return
                    if on_status:
                        on_status(
                            f"正在朗讀 ({idx}/{total})..." if total > 1 else "正在朗讀..."
                        )
                    stream, source = await _build_mp3_media_source_async(mp3_bytes, mods)
                    if cancel_event.is_set() or self._stopped_flag:
                        _safe_close(stream)
                        return
                    await self._play_prepared_source_async(
                        stream, source, cfg.volume, mods
                    )
            finally:
                with self._lock:
                    if self._active_cancel_event is cancel_event:
                        self._active_cancel_event = None
                        self._speaking = False
                        self._paused = False
            return

        if on_status:
            on_status("正在連線 Microsoft Edge TTS...")

        connector = self._get_connector()
        ready_q: asyncio.Queue[tuple[str, Any]] = asyncio.Queue(
            maxsize=READY_QUEUE_MAXSIZE
        )
        total = len(chunks)
        collected_chunks: list[bytes] = []

        async def _producer() -> None:
            sem = asyncio.Semaphore(PREFETCH_CONCURRENCY)
            in_flight: dict[int, asyncio.Task[tuple[bytes, Any, Any]]] = {}

            async def _synth_and_stage(chunk_text: str) -> tuple[bytes, Any, Any]:
                async with sem:
                    audio_bytes = await synthesize_edge_bytes(
                        text=chunk_text,
                        voice=voice_id,
                        rate=rate_str,
                        pitch=pitch_str,
                        connector=connector,
                        edge_tts_module=self._edge_tts_module,
                    )
                    stream, source = await _build_mp3_media_source_async(
                        audio_bytes, mods
                    )
                    return audio_bytes, stream, source

            def _schedule_ahead(start_idx: int) -> None:
                end_idx = min(total, start_idx + PREFETCH_CONCURRENCY)
                for i in range(start_idx, end_idx):
                    if i not in in_flight:
                        in_flight[i] = asyncio.create_task(_synth_and_stage(chunks[i]))

            try:
                _schedule_ahead(0)
                for i in range(total):
                    if cancel_event.is_set():
                        return
                    task = in_flight.pop(i)
                    _schedule_ahead(i + 1)
                    audio_bytes, stream, source = await task
                    if cancel_event.is_set():
                        _safe_close(stream)
                        return
                    await ready_q.put(("chunk", (i + 1, audio_bytes, stream, source)))
                await ready_q.put(("done", None))
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                await ready_q.put(("error", exc))
            finally:
                for pending in in_flight.values():
                    pending.cancel()
                if in_flight:
                    results = await asyncio.gather(
                        *in_flight.values(), return_exceptions=True
                    )
                    for res in results:
                        if isinstance(res, tuple) and len(res) >= 2:
                            _safe_close(res[1])

        producer_task = asyncio.create_task(_producer())
        with self._lock:
            self._active_producer_task = producer_task

        try:
            current_chunk = 0
            while True:
                if cancel_event.is_set() or self._stopped_flag:
                    return

                if ready_q.empty() and current_chunk > 0 and total > 1 and on_status:
                    on_status(f"緩衝中 ({current_chunk + 1}/{total})...")

                get_task = asyncio.create_task(ready_q.get())
                cancel_task = asyncio.create_task(cancel_event.wait())
                done, pending = await asyncio.wait(
                    {get_task, cancel_task},
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for p in pending:
                    p.cancel()
                if pending:
                    await asyncio.gather(*pending, return_exceptions=True)

                if cancel_event.is_set() or self._stopped_flag:
                    if get_task in done and not get_task.cancelled():
                        kind, payload = get_task.result()
                        if kind == "chunk":
                            _safe_close(payload[2])
                    return

                kind, payload = get_task.result()
                if kind == "done":
                    if len(collected_chunks) == total and total > 0:
                        with self._lock:
                            self._cache_key = cache_key
                            self._cached_chunks = collected_chunks
                            self._cache_complete = True
                    return
                if kind == "error":
                    raise payload

                chunk_num, audio_bytes, stream, source = payload
                current_chunk = chunk_num
                collected_chunks.append(audio_bytes)
                if on_status:
                    on_status(
                        f"正在朗讀 ({chunk_num}/{total})..."
                        if total > 1
                        else "正在朗讀..."
                    )
                await self._play_prepared_source_async(stream, source, cfg.volume, mods)
        finally:
            if not producer_task.done():
                producer_task.cancel()
            await asyncio.gather(producer_task, return_exceptions=True)

            while not ready_q.empty():
                try:
                    kind, payload = ready_q.get_nowait()
                    if kind == "chunk":
                        _safe_close(payload[2])
                except asyncio.QueueEmpty:
                    break

            with self._lock:
                if self._active_producer_task is producer_task:
                    self._active_producer_task = None
                if self._active_cancel_event is cancel_event:
                    self._active_cancel_event = None
                    self._speaking = False
                    self._paused = False

    async def preview_voice_async(
        self,
        voice_id: str,
        locale: str,
        settings: TtsSettings,
    ) -> None:
        """Synthesize and play a short localized preview sample for the given Edge voice."""
        sample = preview_sample_for_locale(locale)
        cfg = settings.normalized()
        self.stop()

        if self._should_use_native_streaming():
            await self._speak_native_streaming_async(
                content=sample,
                voice_id=voice_id,
                rate_str=rate_to_edge_str(cfg.rate),
                pitch_str=pitch_to_edge_str(cfg.pitch),
                volume=cfg.volume,
                cache_key=None,
                on_status=None,
            )
            return

        mods = self._winrt_modules or _import_winrt_playback()
        self._ensure_media_player(mods)

        with self._lock:
            self._stopped_flag = False
            self._using_wave_now = False
            self._speaking = True
            self._paused = False

        connector = self._get_connector()
        try:
            mp3_bytes = await synthesize_edge_bytes(
                text=sample,
                voice=voice_id,
                rate=rate_to_edge_str(cfg.rate),
                pitch=pitch_to_edge_str(cfg.pitch),
                connector=connector,
                edge_tts_module=self._edge_tts_module,
            )
            if self._stopped_flag:
                return
            stream, source = await _build_mp3_media_source_async(mp3_bytes, mods)
            if self._stopped_flag:
                _safe_close(stream)
                return
            await self._play_prepared_source_async(stream, source, cfg.volume, mods)
        finally:
            with self._lock:
                self._speaking = False
                self._paused = False

    async def synthesize_to_file_async(
        self,
        text: str,
        settings: TtsSettings,
        output_path: Path,
    ) -> Path:
        """Synthesize text to an MP3 file, reusing the in-memory cache when available."""
        content = (text or "").strip()
        if not content:
            raise ValueError("沒有可匯出的文字內容。")

        cached = self.get_cached_mp3_bytes(content, settings)
        if cached is not None:
            _write_bytes_atomic(output_path, cached)
            return output_path

        chunks = split_text_for_streaming(content)
        if not chunks:
            raise ValueError("沒有可朗讀的有效文字內容。")

        cfg = settings.normalized()
        voice_id = cfg.edge_voice_id or DEFAULT_EDGE_VOICE_ID
        rate_str = rate_to_edge_str(cfg.rate)
        pitch_str = pitch_to_edge_str(cfg.pitch)
        connector = self._get_connector()
        sem = asyncio.Semaphore(PREFETCH_CONCURRENCY)

        async def _synth_one(piece: str) -> bytes:
            async with sem:
                return await synthesize_edge_bytes(
                    text=piece,
                    voice=voice_id,
                    rate=rate_str,
                    pitch=pitch_str,
                    connector=connector,
                    edge_tts_module=self._edge_tts_module,
                )

        chunk_bytes = list(await asyncio.gather(*(_synth_one(c) for c in chunks)))
        combined = b"".join(chunk_bytes)
        _write_bytes_atomic(output_path, combined)

        with self._lock:
            self._cache_key = (content, voice_id, rate_str, pitch_str)
            self._cached_chunks = chunk_bytes
            self._cache_complete = True

        return output_path


def _write_bytes_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_bytes(data)
    os.replace(tmp_path, path)
