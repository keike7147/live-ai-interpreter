from __future__ import annotations

import asyncio
import time
from collections import deque
from typing import Callable, Deque, List, Optional

import numpy as np
import sounddevice as sd

from .audio_devices import list_audio_devices, pcm_float32_to_wav_bytes
from .config import RuntimeConfig


def _resample_1d(audio: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    if src_sr == dst_sr or len(audio) == 0:
        return audio
    new_len = max(1, int(round(len(audio) * dst_sr / src_sr)))
    x_old = np.linspace(0.0, 1.0, len(audio), endpoint=False)
    x_new = np.linspace(0.0, 1.0, new_len, endpoint=False)
    return np.interp(x_new, x_old, audio).astype(np.float32)


class VADCapture:
    """Microphone capture with energy-based Voice Activity Detection (VAD)."""

    def __init__(
        self,
        config: RuntimeConfig,
        loop: asyncio.AbstractEventLoop,
        segment_queue: asyncio.Queue,
        on_level: Optional[Callable[[dict], None]] = None,
        on_error: Optional[Callable[[str], None]] = None,
        should_suppress: Optional[Callable[[], bool]] = None,
    ) -> None:
        self.config = config
        self.loop = loop
        self.segment_queue = segment_queue
        self.on_level = on_level
        self.on_error = on_error
        self.should_suppress = should_suppress

        self._stream: Optional[sd.InputStream] = None
        self._active = False
        self._capture_sr = 16000
        self._pre_roll: Deque[np.ndarray] = deque(maxlen=8)
        self._speech_frames: List[np.ndarray] = []
        self._in_speech = False
        self._speech_samples = 0
        self._silence_samples = 0
        self._last_level_emit = 0.0

    @property
    def is_active(self) -> bool:
        return self._active and self._stream is not None

    def _reset_vad_state(self) -> None:
        self._pre_roll.clear()
        self._speech_frames.clear()
        self._in_speech = False
        self._speech_samples = 0
        self._silence_samples = 0

    def _emit_level(self, rms: float, suppressed: bool = False) -> None:
        if not self.on_level:
            return
        now = time.monotonic()
        if now - self._last_level_emit < 0.065:  # ~15 Hz
            return
        self._last_level_emit = now
        payload = {
            "rms": round(rms, 5),
            "is_speaking": self._in_speech and not suppressed,
            "threshold": self.config.vad_energy_threshold,
            "suppressed": suppressed,
        }
        try:
            self.loop.call_soon_threadsafe(self.on_level, payload)
        except RuntimeError:
            pass

    def _flush_segment(self) -> None:
        if not self._speech_frames:
            self._reset_vad_state()
            return
        min_samples = int(self._capture_sr * self.config.vad_min_speech_duration)
        if self._speech_samples >= min_samples:
            audio = np.concatenate(self._speech_frames, axis=0)
            target_sr = self.config.audio_sample_rate
            if self._capture_sr != target_sr:
                audio = _resample_1d(audio, self._capture_sr, target_sr)
            wav_bytes = pcm_float32_to_wav_bytes(audio, sample_rate=target_sr)
            try:
                self.loop.call_soon_threadsafe(self.segment_queue.put_nowait, wav_bytes)
            except RuntimeError:
                pass
        self._reset_vad_state()

    def _audio_callback(self, indata: np.ndarray, frames: int, time_info, status) -> None:
        if not self._active:
            return
        mono = indata[:, 0].copy() if indata.ndim > 1 else indata.copy()
        rms = float(np.sqrt(np.mean(np.square(mono, dtype=np.float32))))

        if self.should_suppress and self.should_suppress():
            if self._in_speech or self._speech_frames:
                self._reset_vad_state()
            self._emit_level(rms, suppressed=True)
            return

        threshold = self.config.vad_energy_threshold

        if rms >= threshold:
            if not self._in_speech:
                self._in_speech = True
                if self._pre_roll:
                    self._speech_frames.extend(self._pre_roll)
                    self._speech_samples += sum(len(chunk) for chunk in self._pre_roll)
                    self._pre_roll.clear()
            self._speech_frames.append(mono)
            self._speech_samples += len(mono)
            self._silence_samples = 0

            max_samples = int(self._capture_sr * self.config.vad_max_speech_duration)
            if self._speech_samples >= max_samples:
                self._flush_segment()
        else:
            if self._in_speech:
                self._speech_frames.append(mono)
                self._speech_samples += len(mono)
                self._silence_samples += len(mono)
                silence_limit = int(self._capture_sr * self.config.vad_silence_duration)
                breath_speech_min = int(self._capture_sr * 1.4)
                breath_silence_limit = int(self._capture_sr * 0.12)
                if self._silence_samples >= silence_limit or (
                    self._speech_samples >= breath_speech_min
                    and self._silence_samples >= breath_silence_limit
                ):
                    self._flush_segment()
            else:
                self._pre_roll.append(mono)

        self._emit_level(rms, suppressed=False)

    def start(self, device_id: Optional[int] = None) -> None:
        self.stop()
        self._reset_vad_state()

        target_dev = device_id
        if target_dev is None:
            devices = list_audio_devices()
            target_dev = devices.get("default_input_id")

        if target_dev is None:
            raise RuntimeError("未检测到可用的麦克风输入设备，请检查麦克风连接后刷新设备列表。")

        desired_sr = self.config.audio_sample_rate
        dev_info = sd.query_devices(target_dev)
        native_sr = int(dev_info.get("default_samplerate", 48000) or 48000)

        sr_candidates = [native_sr] if native_sr == desired_sr else [native_sr, desired_sr]
        last_exc: Optional[Exception] = None
        for sr in sr_candidates:
            try:
                blocksize = max(256, int(sr * 0.03))
                stream = sd.InputStream(
                    device=target_dev,
                    samplerate=sr,
                    channels=1,
                    dtype="float32",
                    blocksize=blocksize,
                    callback=self._audio_callback,
                )
                stream.start()
                self._capture_sr = sr
                self._stream = stream
                self._active = True
                return
            except Exception as exc:
                last_exc = exc

        raise RuntimeError(f"无法打开麦克风设备 (ID={target_dev}): {last_exc}")

    def stop(self) -> None:
        self._active = False
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        self._reset_vad_state()
        if self.on_level:
            try:
                self.loop.call_soon_threadsafe(
                    self.on_level,
                    {"rms": 0.0, "is_speaking": False, "threshold": self.config.vad_energy_threshold},
                )
            except RuntimeError:
                pass
