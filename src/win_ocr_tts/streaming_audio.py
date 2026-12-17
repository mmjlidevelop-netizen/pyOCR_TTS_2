"""Zero-dependency Windows 11 native streaming MP3 decoder (msacm32) and PCM player (winmm).

Enables true frame-by-frame progressive playback of Microsoft Edge TTS
(audio-24khz-48kbitrate-mono-mp3) within ~2 ms of the first WebSocket audio frame
arriving—with zero external audio libraries (no pygame/miniaudio/ffmpeg).
"""

from __future__ import annotations

import asyncio
import ctypes
import sys
import threading
from typing import Any

import numpy as np

PCM_SAMPLE_RATE = 24000
PCM_CHANNELS = 1
PCM_BITS_PER_SAMPLE = 16
PCM_BLOCK_ALIGN = PCM_CHANNELS * (PCM_BITS_PER_SAMPLE // 8)
PCM_BYTES_PER_SEC = PCM_SAMPLE_RATE * PCM_BLOCK_ALIGN
MP3_BITRATE_BPS = 48000
MP3_FRAME_SIZE_24K_48K = 144  # 72 * 48000 / 24000 (MPEG-2 Layer III)

_WAVE_FORMAT_PCM = 0x0001
_WAVE_FORMAT_MPEGLAYER3 = 0x0055
_MPEGLAYER3_ID_MPEG = 1
_MPEGLAYER3_FLAG_PADDING_OFF = 2

_ACM_STREAMSIZEF_SOURCE = 0x00000000
_ACM_STREAMCONVERTF_BLOCKALIGN = 0x00000004
_ACM_STREAMCONVERTF_START = 0x00000010
_ACM_STREAMCONVERTF_END = 0x00000020

_WAVE_MAPPER = 0xFFFFFFFF
_CALLBACK_NULL = 0x00000000
_WHDR_DONE = 0x00000001

if sys.platform == "win32":
    from ctypes import wintypes

    class _WAVEFORMATEX(ctypes.Structure):
        _pack_ = 1
        _fields_ = [
            ("wFormatTag", wintypes.WORD),
            ("nChannels", wintypes.WORD),
            ("nSamplesPerSec", wintypes.DWORD),
            ("nAvgBytesPerSec", wintypes.DWORD),
            ("nBlockAlign", wintypes.WORD),
            ("wBitsPerSample", wintypes.WORD),
            ("cbSize", wintypes.WORD),
        ]

    class _MPEGLAYER3WAVEFORMAT(ctypes.Structure):
        _pack_ = 1
        _fields_ = [
            ("wfx", _WAVEFORMATEX),
            ("wID", wintypes.WORD),
            ("fdwFlags", wintypes.DWORD),
            ("nBlockSize", wintypes.WORD),
            ("nFramesPerBlock", wintypes.WORD),
            ("nCodecDelay", wintypes.WORD),
        ]

    class _ACMSTREAMHEADER(ctypes.Structure):
        _fields_ = [
            ("cbStruct", wintypes.DWORD),
            ("fdwStatus", wintypes.DWORD),
            ("dwUser", ctypes.c_size_t),
            ("pbSrc", ctypes.c_void_p),
            ("cbSrcLength", wintypes.DWORD),
            ("cbSrcLengthUsed", wintypes.DWORD),
            ("dwSrcUser", ctypes.c_size_t),
            ("pbDst", ctypes.c_void_p),
            ("cbDstLength", wintypes.DWORD),
            ("cbDstLengthUsed", wintypes.DWORD),
            ("dwDstUser", ctypes.c_size_t),
            ("dwReservedDriver", wintypes.DWORD * 15),
        ]

    class _WAVEHDR(ctypes.Structure):
        _fields_ = [
            ("lpData", ctypes.c_void_p),
            ("dwBufferLength", wintypes.DWORD),
            ("dwBytesRecorded", wintypes.DWORD),
            ("dwUser", ctypes.c_size_t),
            ("dwFlags", wintypes.DWORD),
            ("dwLoops", wintypes.DWORD),
            ("lpNext", ctypes.c_void_p),
            ("reserved", ctypes.c_size_t),
        ]


_MSACM_DLL: Any = None
_WINMM_DLL: Any = None
_DLL_LOCK = threading.Lock()


def _get_msacm() -> Any:
    global _MSACM_DLL
    if sys.platform != "win32":
        raise RuntimeError("msacm32 僅支援 Windows 平台。")
    with _DLL_LOCK:
        if _MSACM_DLL is None:
            dll = ctypes.WinDLL("msacm32")
            dll.acmStreamOpen.argtypes = [
                ctypes.POINTER(ctypes.c_void_p),
                ctypes.c_void_p,
                ctypes.c_void_p,
                ctypes.c_void_p,
                ctypes.c_void_p,
                ctypes.c_size_t,
                ctypes.c_size_t,
                wintypes.DWORD,
            ]
            dll.acmStreamOpen.restype = wintypes.DWORD

            dll.acmStreamSize.argtypes = [
                ctypes.c_void_p,
                wintypes.DWORD,
                ctypes.POINTER(wintypes.DWORD),
                wintypes.DWORD,
            ]
            dll.acmStreamSize.restype = wintypes.DWORD

            dll.acmStreamPrepareHeader.argtypes = [
                ctypes.c_void_p,
                ctypes.c_void_p,
                wintypes.DWORD,
            ]
            dll.acmStreamPrepareHeader.restype = wintypes.DWORD

            dll.acmStreamConvert.argtypes = [
                ctypes.c_void_p,
                ctypes.c_void_p,
                wintypes.DWORD,
            ]
            dll.acmStreamConvert.restype = wintypes.DWORD

            dll.acmStreamUnprepareHeader.argtypes = [
                ctypes.c_void_p,
                ctypes.c_void_p,
                wintypes.DWORD,
            ]
            dll.acmStreamUnprepareHeader.restype = wintypes.DWORD

            dll.acmStreamClose.argtypes = [ctypes.c_void_p, wintypes.DWORD]
            dll.acmStreamClose.restype = wintypes.DWORD
            _MSACM_DLL = dll
        return _MSACM_DLL


def _get_winmm() -> Any:
    global _WINMM_DLL
    if sys.platform != "win32":
        raise RuntimeError("winmm 僅支援 Windows 平台。")
    with _DLL_LOCK:
        if _WINMM_DLL is None:
            dll = ctypes.WinDLL("winmm")
            dll.waveOutOpen.argtypes = [
                ctypes.POINTER(ctypes.c_void_p),
                wintypes.UINT,
                ctypes.c_void_p,
                ctypes.c_size_t,
                ctypes.c_size_t,
                wintypes.DWORD,
            ]
            dll.waveOutOpen.restype = wintypes.DWORD

            dll.waveOutPrepareHeader.argtypes = [
                ctypes.c_void_p,
                ctypes.c_void_p,
                wintypes.UINT,
            ]
            dll.waveOutPrepareHeader.restype = wintypes.DWORD

            dll.waveOutWrite.argtypes = [
                ctypes.c_void_p,
                ctypes.c_void_p,
                wintypes.UINT,
            ]
            dll.waveOutWrite.restype = wintypes.DWORD

            dll.waveOutUnprepareHeader.argtypes = [
                ctypes.c_void_p,
                ctypes.c_void_p,
                wintypes.UINT,
            ]
            dll.waveOutUnprepareHeader.restype = wintypes.DWORD

            dll.waveOutPause.argtypes = [ctypes.c_void_p]
            dll.waveOutPause.restype = wintypes.DWORD

            dll.waveOutRestart.argtypes = [ctypes.c_void_p]
            dll.waveOutRestart.restype = wintypes.DWORD

            dll.waveOutReset.argtypes = [ctypes.c_void_p]
            dll.waveOutReset.restype = wintypes.DWORD

            dll.waveOutSetVolume.argtypes = [ctypes.c_void_p, wintypes.DWORD]
            dll.waveOutSetVolume.restype = wintypes.DWORD

            dll.waveOutClose.argtypes = [ctypes.c_void_p]
            dll.waveOutClose.restype = wintypes.DWORD
            _WINMM_DLL = dll
        return _WINMM_DLL


class LeadingSilenceTrimmer:
    """Conservatively trims leading digital silence from initial 16-bit PCM frames."""

    def __init__(
        self,
        threshold: int = 64,
        max_trim_ms: int = 250,
        sample_rate: int = PCM_SAMPLE_RATE,
    ) -> None:
        self._threshold = max(0, int(threshold))
        self._remaining_trim_samples = max(0, int(sample_rate * max_trim_ms / 1000))
        self._active = self._threshold > 0 and self._remaining_trim_samples > 0

    def process(self, pcm16_bytes: bytes) -> bytes:
        if not self._active or not pcm16_bytes:
            return pcm16_bytes
        usable_len = len(pcm16_bytes) - (len(pcm16_bytes) % 2)
        if usable_len <= 0:
            return b""

        samples = np.frombuffer(pcm16_bytes[:usable_len], dtype=np.int16)
        loud_indices = np.flatnonzero(np.abs(samples.astype(np.int32)) >= self._threshold)
        if loud_indices.size > 0:
            first_loud = int(loud_indices[0])
            trim_n = min(first_loud, self._remaining_trim_samples)
            self._active = False
            self._remaining_trim_samples = 0
            return pcm16_bytes[trim_n * 2 :]

        # Entire chunk is below threshold; trim up to remaining budget
        if samples.size <= self._remaining_trim_samples:
            self._remaining_trim_samples -= int(samples.size)
            if self._remaining_trim_samples <= 0:
                self._active = False
            return b""

        trim_n = self._remaining_trim_samples
        self._remaining_trim_samples = 0
        self._active = False
        return pcm16_bytes[trim_n * 2 :]


def trim_leading_silence(
    pcm16_bytes: bytes,
    threshold: int = 64,
    max_trim_ms: int = 250,
    sample_rate: int = PCM_SAMPLE_RATE,
) -> bytes:
    """Trim leading pure digital silence from a single 16-bit PCM buffer."""
    return LeadingSilenceTrimmer(
        threshold=threshold,
        max_trim_ms=max_trim_ms,
        sample_rate=sample_rate,
    ).process(pcm16_bytes)


class StreamingMp3Decoder:
    """Streaming Windows msacm32 decoder: 24kHz 48kbps mono MP3 -> 24kHz 16-bit mono PCM."""

    def __init__(self) -> None:
        self._msacm = _get_msacm()
        self._src_fmt = _MPEGLAYER3WAVEFORMAT()
        self._src_fmt.wfx.wFormatTag = _WAVE_FORMAT_MPEGLAYER3
        self._src_fmt.wfx.nChannels = PCM_CHANNELS
        self._src_fmt.wfx.nSamplesPerSec = PCM_SAMPLE_RATE
        self._src_fmt.wfx.nAvgBytesPerSec = MP3_BITRATE_BPS // 8
        self._src_fmt.wfx.nBlockAlign = 1
        self._src_fmt.wfx.wBitsPerSample = 0
        self._src_fmt.wfx.cbSize = 12
        self._src_fmt.wID = _MPEGLAYER3_ID_MPEG
        self._src_fmt.fdwFlags = _MPEGLAYER3_FLAG_PADDING_OFF
        self._src_fmt.nBlockSize = MP3_FRAME_SIZE_24K_48K
        self._src_fmt.nFramesPerBlock = 1
        self._src_fmt.nCodecDelay = 0

        self._dst_fmt = _WAVEFORMATEX()
        self._dst_fmt.wFormatTag = _WAVE_FORMAT_PCM
        self._dst_fmt.nChannels = PCM_CHANNELS
        self._dst_fmt.nSamplesPerSec = PCM_SAMPLE_RATE
        self._dst_fmt.wBitsPerSample = PCM_BITS_PER_SAMPLE
        self._dst_fmt.nBlockAlign = PCM_BLOCK_ALIGN
        self._dst_fmt.nAvgBytesPerSec = PCM_BYTES_PER_SEC
        self._dst_fmt.cbSize = 0

        self._has = ctypes.c_void_p()
        rc = self._msacm.acmStreamOpen(
            ctypes.byref(self._has),
            None,
            ctypes.byref(self._src_fmt),
            ctypes.byref(self._dst_fmt),
            None,
            0,
            0,
            0,
        )
        if rc != 0:
            raise RuntimeError(f"無法開啟 Windows 原生 MP3 解碼器 (acmStreamOpen={rc})")
        self._pending = bytearray()
        self._started = False

    def decode(self, mp3_chunk: bytes, flush: bool = False) -> bytes:
        if not self._has.value:
            return b""
        if mp3_chunk:
            self._pending.extend(mp3_chunk)
        if not self._pending:
            return b""

        src_len = len(self._pending)
        src_buf = (ctypes.c_ubyte * src_len).from_buffer_copy(self._pending)

        dst_size = wintypes.DWORD(0)
        rc = self._msacm.acmStreamSize(
            self._has, src_len, ctypes.byref(dst_size), _ACM_STREAMSIZEF_SOURCE
        )
        if rc != 0 or dst_size.value == 0:
            dst_len = max(8192, src_len * 16)
        else:
            dst_len = max(4096, int(dst_size.value) + 4096)

        dst_buf = (ctypes.c_ubyte * dst_len)()
        hdr = _ACMSTREAMHEADER()
        hdr.cbStruct = ctypes.sizeof(_ACMSTREAMHEADER)
        hdr.pbSrc = ctypes.addressof(src_buf)
        hdr.cbSrcLength = src_len
        hdr.pbDst = ctypes.addressof(dst_buf)
        hdr.cbDstLength = dst_len

        rc = self._msacm.acmStreamPrepareHeader(self._has, ctypes.byref(hdr), 0)
        if rc != 0:
            raise RuntimeError(f"MP3 解碼緩衝準備失敗 (acmStreamPrepareHeader={rc})")

        if flush:
            flags = _ACM_STREAMCONVERTF_END
            if not self._started:
                flags |= _ACM_STREAMCONVERTF_START
                self._started = True
        else:
            flags = _ACM_STREAMCONVERTF_BLOCKALIGN
            if not self._started:
                flags |= _ACM_STREAMCONVERTF_START
                self._started = True

        try:
            rc = self._msacm.acmStreamConvert(self._has, ctypes.byref(hdr), flags)
            if rc != 0:
                raise RuntimeError(f"MP3 即時解碼失敗 (acmStreamConvert={rc})")
            used = int(hdr.cbSrcLengthUsed)
            produced = int(hdr.cbDstLengthUsed)
            if used > 0:
                del self._pending[:used]
            elif flush:
                self._pending.clear()
            return bytes(dst_buf[:produced])
        finally:
            self._msacm.acmStreamUnprepareHeader(self._has, ctypes.byref(hdr), 0)

    def close(self) -> None:
        if self._has.value:
            try:
                self._msacm.acmStreamClose(self._has, 0)
            except Exception:
                pass
            self._has = ctypes.c_void_p()
        self._pending.clear()


class WaveOutStreamPlayer:
    """Pre-warmed, zero-jitter Windows winmm.dll streaming 24kHz 16-bit mono PCM player."""

    def __init__(self) -> None:
        self._winmm = _get_winmm()
        self._lock = threading.Lock()
        self._hwo = ctypes.c_void_p()
        self._live_buffers: list[tuple[Any, Any]] = []
        self._paused = False
        self._volume = 1.0

    def ensure_open(self) -> None:
        with self._lock:
            if self._hwo.value:
                return
            fmt = _WAVEFORMATEX()
            fmt.wFormatTag = _WAVE_FORMAT_PCM
            fmt.nChannels = PCM_CHANNELS
            fmt.nSamplesPerSec = PCM_SAMPLE_RATE
            fmt.wBitsPerSample = PCM_BITS_PER_SAMPLE
            fmt.nBlockAlign = PCM_BLOCK_ALIGN
            fmt.nAvgBytesPerSec = PCM_BYTES_PER_SEC
            fmt.cbSize = 0

            hwo = ctypes.c_void_p()
            rc = self._winmm.waveOutOpen(
                ctypes.byref(hwo),
                _WAVE_MAPPER,
                ctypes.byref(fmt),
                0,
                0,
                _CALLBACK_NULL,
            )
            if rc != 0:
                raise RuntimeError(f"無法開啟 Windows 音訊輸出裝置 (waveOutOpen={rc})")
            self._hwo = hwo
            self._apply_volume_locked(self._volume)

    def _apply_volume_locked(self, volume: float) -> None:
        if not self._hwo.value:
            return
        clamped = max(0.0, min(1.0, float(volume)))
        level = int(round(clamped * 0xFFFF))
        dw_vol = (level << 16) | level
        self._winmm.waveOutSetVolume(self._hwo, dw_vol)

    def set_volume(self, volume: float) -> None:
        with self._lock:
            self._volume = max(0.0, min(1.0, float(volume)))
            self._apply_volume_locked(self._volume)

    def _reclaim_done_locked(self) -> None:
        if not self._hwo.value or not self._live_buffers:
            return
        still_active: list[tuple[Any, Any]] = []
        for hdr, buf in self._live_buffers:
            if hdr.dwFlags & _WHDR_DONE:
                self._winmm.waveOutUnprepareHeader(
                    self._hwo, ctypes.byref(hdr), ctypes.sizeof(_WAVEHDR)
                )
            else:
                still_active.append((hdr, buf))
        self._live_buffers = still_active

    def write_pcm(self, pcm16_bytes: bytes) -> None:
        if not pcm16_bytes:
            return
        self.ensure_open()
        with self._lock:
            if not self._hwo.value:
                return
            self._reclaim_done_locked()
            c_buf = (ctypes.c_ubyte * len(pcm16_bytes)).from_buffer_copy(pcm16_bytes)
            hdr = _WAVEHDR()
            hdr.lpData = ctypes.addressof(c_buf)
            hdr.dwBufferLength = len(pcm16_bytes)

            rc = self._winmm.waveOutPrepareHeader(
                self._hwo, ctypes.byref(hdr), ctypes.sizeof(_WAVEHDR)
            )
            if rc != 0:
                raise RuntimeError(f"音訊緩衝區準備失敗 (waveOutPrepareHeader={rc})")

            rc = self._winmm.waveOutWrite(
                self._hwo, ctypes.byref(hdr), ctypes.sizeof(_WAVEHDR)
            )
            if rc != 0:
                self._winmm.waveOutUnprepareHeader(
                    self._hwo, ctypes.byref(hdr), ctypes.sizeof(_WAVEHDR)
                )
                raise RuntimeError(f"音訊輸出失敗 (waveOutWrite={rc})")

            self._live_buffers.append((hdr, c_buf))

    def has_pending_audio(self) -> bool:
        with self._lock:
            self._reclaim_done_locked()
            return bool(self._live_buffers)

    async def drain_async(self, cancel_event: asyncio.Event | None = None) -> None:
        """Wait asynchronously until all queued PCM buffers finish playing or cancelled."""
        while self.has_pending_audio():
            if cancel_event is not None and cancel_event.is_set():
                return
            await asyncio.sleep(0.015)

    def pause(self) -> bool:
        with self._lock:
            if not self._hwo.value or self._paused:
                return False
            rc = self._winmm.waveOutPause(self._hwo)
            if rc == 0:
                self._paused = True
                return True
            return False

    def resume(self) -> bool:
        with self._lock:
            if not self._hwo.value or not self._paused:
                return False
            rc = self._winmm.waveOutRestart(self._hwo)
            if rc == 0:
                self._paused = False
                return True
            return False

    def stop(self) -> None:
        """Immediately halt playback, flush queued buffers, and restore ready state."""
        with self._lock:
            if not self._hwo.value:
                self._paused = False
                return
            was_paused = self._paused
            self._winmm.waveOutReset(self._hwo)
            self._reclaim_done_locked()
            # Ensure device does not remain stuck in paused state on next write
            if was_paused:
                self._winmm.waveOutRestart(self._hwo)
            self._paused = False

    def close(self) -> None:
        with self._lock:
            if not self._hwo.value:
                self._paused = False
                return
            try:
                self._winmm.waveOutReset(self._hwo)
                self._reclaim_done_locked()
                self._winmm.waveOutClose(self._hwo)
            except Exception:
                pass
            self._hwo = ctypes.c_void_p()
            self._live_buffers.clear()
            self._paused = False


_NATIVE_AVAILABLE_CACHE: bool | None = None


def is_native_streaming_available() -> bool:
    """Return True if Windows native msacm32 MP3 decoder + winmm waveOut are available."""
    global _NATIVE_AVAILABLE_CACHE
    if _NATIVE_AVAILABLE_CACHE is not None:
        return _NATIVE_AVAILABLE_CACHE
    if sys.platform != "win32":
        _NATIVE_AVAILABLE_CACHE = False
        return False
    try:
        dec = StreamingMp3Decoder()
        dec.close()
        _get_winmm()
        _NATIVE_AVAILABLE_CACHE = True
    except Exception:
        _NATIVE_AVAILABLE_CACHE = False
    return _NATIVE_AVAILABLE_CACHE
