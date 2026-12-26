from __future__ import annotations

import asyncio
import io
import math
import queue
import subprocess
import time
import wave
from typing import Awaitable, Callable, Dict, List, Optional, Tuple

import miniaudio
import numpy as np
import sounddevice as sd

VIRTUAL_KEYWORDS = (
    "cable input",
    "cable output",
    "vb-audio",
    "virtual",
    "voicemeeter",
    "blackhole",
    "soundflower",
)


def _is_virtual_device(name: str) -> bool:
    lowered = name.lower()
    return any(kw in lowered for kw in VIRTUAL_KEYWORDS)


def _find_hostapi(hostapis: list, keyword: str) -> Optional[int]:
    for idx, api in enumerate(hostapis):
        if keyword in str(api.get("name", "")).lower():
            return idx
    return None


def list_audio_devices() -> Dict[str, object]:
    devices = sd.query_devices()
    hostapis = sd.query_hostapis()
    # Use Windows WASAPI for inputs so physical mics stay active when OS default input is set to VB-Cable;
    # use MME for outputs so playback from asyncio worker threads never hits WASAPI COM -9999 errors.
    input_api_idx = _find_hostapi(hostapis, "wasapi")
    if input_api_idx is None:
        input_api_idx = _find_hostapi(hostapis, "mme")
    output_api_idx = _find_hostapi(hostapis, "mme")
    if output_api_idx is None:
        output_api_idx = _find_hostapi(hostapis, "directsound")

    default_in_raw, default_out_raw = sd.default.device
    default_in_id = int(default_in_raw) if default_in_raw is not None and default_in_raw >= 0 else None
    default_out_id = int(default_out_raw) if default_out_raw is not None and default_out_raw >= 0 else None

    def _collect_inputs(filter_api: Optional[int]) -> List[dict]:
        res: List[dict] = []
        for idx, dev in enumerate(devices):
            api_idx = int(dev.get("hostapi", -1))
            if filter_api is not None and api_idx != filter_api:
                continue
            max_in = int(dev.get("max_input_channels", 0))
            if max_in <= 0:
                continue
            api_name = str(hostapis[api_idx].get("name", "")) if 0 <= api_idx < len(hostapis) else ""
            name = str(dev.get("name", f"Device {idx}"))
            default_sr = int(dev.get("default_samplerate", 48000) or 48000)
            res.append(
                {
                    "id": idx,
                    "name": name,
                    "hostapi": api_name,
                    "channels": max_in,
                    "default_samplerate": default_sr,
                    "is_virtual": _is_virtual_device(name),
                    "is_default": idx == default_in_id,
                }
            )
        return res

    def _collect_outputs(filter_api: Optional[int]) -> List[dict]:
        res: List[dict] = []
        for idx, dev in enumerate(devices):
            api_idx = int(dev.get("hostapi", -1))
            if filter_api is not None and api_idx != filter_api:
                continue
            max_out = int(dev.get("max_output_channels", 0))
            if max_out <= 0:
                continue
            api_name = str(hostapis[api_idx].get("name", "")) if 0 <= api_idx < len(hostapis) else ""
            name = str(dev.get("name", f"Device {idx}"))
            default_sr = int(dev.get("default_samplerate", 48000) or 48000)
            res.append(
                {
                    "id": idx,
                    "name": name,
                    "hostapi": api_name,
                    "channels": max_out,
                    "default_samplerate": default_sr,
                    "is_virtual": _is_virtual_device(name),
                    "is_default": idx == default_out_id,
                }
            )
        return res

    inputs = _collect_inputs(input_api_idx) or _collect_inputs(None)
    outputs = _collect_outputs(output_api_idx) or _collect_outputs(None)

    # Prefer a real physical microphone (never default to virtual cable, Sound Mapper, or Stereo Mix)
    def _is_real_mic(d: dict) -> bool:
        low = d["name"].lower()
        return (
            not d["is_virtual"]
            and "sound mapper" not in low
            and "主声音" not in low
            and "立体声混音" not in low
            and "stereo mix" not in low
        )

    default_in_obj = next((d for d in inputs if d["is_default"] and _is_real_mic(d)), None)
    if default_in_obj is None:
        default_in_obj = next((d for d in inputs if _is_real_mic(d)), inputs[0] if inputs else None)
    resolved_in_default = default_in_obj["id"] if default_in_obj else None

    resolved_out_default = next((d["id"] for d in outputs if d["is_default"]), None)
    if resolved_out_default is None and outputs:
        # Prefer non-virtual physical speaker if no system default matched MME, otherwise first
        physical = next((d for d in outputs if not d["is_virtual"]), outputs[0])
        resolved_out_default = physical["id"]
        physical["is_default"] = True

    return {
        "inputs": inputs,
        "outputs": outputs,
        "default_input_id": resolved_in_default,
        "default_output_id": resolved_out_default,
    }


def is_output_device_virtual(output_device_id: Optional[int]) -> bool:
    if output_device_id is None:
        return False
    try:
        dev = sd.query_devices(output_device_id)
        return _is_virtual_device(str(dev.get("name", "")))
    except Exception:
        return False


def refresh_audio_devices(is_capturing: bool) -> Dict[str, object]:
    # Avoid sd._terminate()/_initialize() which invalidates active PortAudio streams on Windows
    return list_audio_devices()


def pcm_float32_to_wav_bytes(audio: np.ndarray, sample_rate: int = 16000) -> bytes:
    clipped = np.clip(audio.astype(np.float32, copy=False), -1.0, 1.0)
    pcm16 = (clipped * 32767.0).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm16.tobytes())
    return buf.getvalue()


def _decode_wav_to_pcm(wav_bytes: bytes, target_sr: int, target_channels: int) -> np.ndarray:
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        src_sr = wf.getframerate()
        n_channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        frames = wf.readframes(wf.getnframes())

    if sampwidth != 2:
        raise ValueError(f"Unsupported WAV sample width: {sampwidth}")

    pcm = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    if n_channels > 1:
        pcm = pcm.reshape(-1, n_channels).mean(axis=1)

    if src_sr != target_sr and len(pcm) > 0:
        new_len = max(1, int(round(len(pcm) * target_sr / src_sr)))
        x_old = np.linspace(0.0, 1.0, len(pcm), endpoint=False)
        x_new = np.linspace(0.0, 1.0, new_len, endpoint=False)
        pcm = np.interp(x_new, x_old, pcm).astype(np.float32)

    if target_channels > 1:
        return np.column_stack([pcm] * target_channels)
    return pcm.reshape(-1, 1)


def decode_audio_to_pcm(audio_bytes: bytes, target_sr: int, target_channels: int) -> np.ndarray:
    """Decode WAV or MP3 bytes into float32 PCM shaped (frames, target_channels)."""
    if audio_bytes[:4] == b"RIFF":
        return _decode_wav_to_pcm(audio_bytes, target_sr=target_sr, target_channels=target_channels)
    return decode_mp3_to_pcm(audio_bytes, target_sr=target_sr, target_channels=target_channels)


def decode_mp3_to_pcm(mp3_bytes: bytes, target_sr: int, target_channels: int) -> np.ndarray:
    """Decode MP3 bytes into float32 PCM shaped (frames, target_channels)."""
    try:
        decoded = miniaudio.decode(
            mp3_bytes,
            output_format=miniaudio.SampleFormat.FLOAT32,
            nchannels=target_channels,
            sample_rate=target_sr,
        )
        pcm = np.frombuffer(decoded.samples, dtype=np.float32).copy()
        frames = len(pcm) // target_channels
        return pcm[: frames * target_channels].reshape(frames, target_channels)
    except Exception:
        # Fallback to ffmpeg CLI if available
        cmd = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "mp3",
            "-i",
            "pipe:0",
            "-f",
            "f32le",
            "-ac",
            str(target_channels),
            "-ar",
            str(target_sr),
            "pipe:1",
        ]
        proc = subprocess.run(cmd, input=mp3_bytes, capture_output=True, check=True)
        pcm = np.frombuffer(proc.stdout, dtype=np.float32).copy()
        frames = len(pcm) // target_channels
        return pcm[: frames * target_channels].reshape(frames, target_channels)


def _resolve_output_params(output_device_id: Optional[int]) -> Tuple[Optional[int], int, int]:
    dev_id = output_device_id
    if dev_id is None:
        info = list_audio_devices()
        dev_id = info.get("default_output_id")
    if dev_id is None:
        return None, 48000, 2

    dev = sd.query_devices(dev_id)
    sr = int(dev.get("default_samplerate", 48000) or 48000)
    ch = min(2, max(1, int(dev.get("max_output_channels", 2) or 2)))
    return dev_id, sr, ch


def play_test_tone_sync(output_device_id: Optional[int]) -> Dict[str, object]:
    dev_id, sr, ch = _resolve_output_params(output_device_id)
    duration = 0.42
    t = np.linspace(0, duration, int(sr * duration), endpoint=False, dtype=np.float32)
    # Pleasant two-note notification chime (C5 -> G5)
    half = len(t) // 2
    wave_mono = np.zeros_like(t)
    wave_mono[:half] = 0.22 * np.sin(2.0 * math.pi * 523.25 * t[:half])
    wave_mono[half:] = 0.22 * np.sin(2.0 * math.pi * 783.99 * t[half:])
    # Smooth fade in/out to avoid click
    fade = min(400, len(wave_mono) // 8)
    wave_mono[:fade] *= np.linspace(0.0, 1.0, fade, dtype=np.float32)
    wave_mono[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)

    pcm = np.column_stack([wave_mono] * ch) if ch > 1 else wave_mono.reshape(-1, 1)
    with sd.OutputStream(device=dev_id, samplerate=sr, channels=ch, dtype="float32") as stream:
        stream.write(pcm)
    dev_name = str(sd.query_devices(dev_id).get("name", "Default")) if dev_id is not None else "Default"
    return {"device_id": dev_id, "device_name": dev_name, "samplerate": sr, "channels": ch}


PlaybackCallback = Callable[[], Awaitable[None]]


class PlaybackWorker:
    """Sequential audio playback queue ensuring TTS outputs never overlap."""

    def __init__(self) -> None:
        self._queue: asyncio.Queue = asyncio.Queue()
        self._task: Optional[asyncio.Task] = None
        self._cancel_current = False
        self._is_playing = False
        self._last_play_end = 0.0

    def is_echo_window(self, cooldown_sec: float = 0.28) -> bool:
        if self._is_playing or not self._queue.empty():
            return True
        if self._last_play_end > 0.0 and (time.monotonic() - self._last_play_end) < cooldown_sec:
            return True
        return False

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run_loop(), name="playback-worker")

    async def stop(self) -> None:
        self._cancel_current = True
        self.clear_pending()
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None

    def clear_pending(self) -> None:
        self._cancel_current = True
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
                self._queue.task_done()
            except asyncio.QueueEmpty:
                break

    async def enqueue(
        self,
        mp3_bytes: bytes,
        output_device_id: Optional[int],
        on_start: Optional[PlaybackCallback] = None,
        on_done: Optional[PlaybackCallback] = None,
        on_error: Optional[Callable[[str], Awaitable[None]]] = None,
    ) -> None:
        self._cancel_current = False
        await self._queue.put(("buffer", mp3_bytes, output_device_id, on_start, on_done, on_error))

    async def enqueue_stream(
        self,
        pcm_queue: queue.Queue,
        src_sr: int,
        output_device_id: Optional[int],
        on_start: Optional[PlaybackCallback] = None,
        on_done: Optional[PlaybackCallback] = None,
        on_error: Optional[Callable[[str], Awaitable[None]]] = None,
    ) -> None:
        self._cancel_current = False
        await self._queue.put(
            ("stream", (pcm_queue, src_sr), output_device_id, on_start, on_done, on_error)
        )

    def _play_pcm_blocking(self, mp3_bytes: bytes, output_device_id: Optional[int]) -> None:
        dev_id, sr, ch = _resolve_output_params(output_device_id)
        pcm = decode_audio_to_pcm(mp3_bytes, target_sr=sr, target_channels=ch)
        if pcm.size == 0:
            return
        chunk_frames = max(512, int(sr * 0.08))
        with sd.OutputStream(
            device=dev_id,
            samplerate=sr,
            channels=ch,
            dtype="float32",
            blocksize=chunk_frames,
        ) as stream:
            total = len(pcm)
            pos = 0
            while pos < total:
                if self._cancel_current:
                    break
                end = min(pos + chunk_frames, total)
                stream.write(pcm[pos:end])
                pos = end

    def _play_stream_blocking(
        self, pcm_queue: queue.Queue, src_sr: int, output_device_id: Optional[int]
    ) -> None:
        dev_id, dst_sr, ch = _resolve_output_params(output_device_id)
        blocksize = max(256, int(dst_sr * 0.04))
        leftover = b""
        with sd.OutputStream(
            device=dev_id,
            samplerate=dst_sr,
            channels=ch,
            dtype="float32",
            blocksize=blocksize,
        ) as stream:
            while not self._cancel_current:
                try:
                    chunk = pcm_queue.get(timeout=15.0)
                except queue.Empty:
                    break
                if chunk is None:
                    break
                if not chunk:
                    continue

                raw = leftover + chunk
                even_len = len(raw) - (len(raw) % 2)
                leftover = raw[even_len:]
                if even_len == 0:
                    continue

                mono = np.frombuffer(raw[:even_len], dtype=np.int16).astype(np.float32) / 32768.0
                if src_sr != dst_sr and len(mono) > 0:
                    new_len = max(1, int(round(len(mono) * dst_sr / src_sr)))
                    x_old = np.linspace(0.0, 1.0, len(mono), endpoint=False)
                    x_new = np.linspace(0.0, 1.0, new_len, endpoint=False)
                    mono = np.interp(x_new, x_old, mono).astype(np.float32)

                pcm = np.column_stack([mono] * ch) if ch > 1 else mono.reshape(-1, 1)
                stream.write(pcm)

    async def _run_loop(self) -> None:
        while True:
            item = await self._queue.get()
            kind, payload, output_device_id, on_start, on_done, on_error = item
            try:
                self._cancel_current = False
                self._is_playing = True
                if on_start:
                    await on_start()
                if kind == "stream":
                    pcm_queue, src_sr = payload
                    await asyncio.to_thread(
                        self._play_stream_blocking, pcm_queue, src_sr, output_device_id
                    )
                else:
                    await asyncio.to_thread(self._play_pcm_blocking, payload, output_device_id)
                if on_done:
                    await on_done()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if on_error:
                    await on_error(f"音频输出失败: {exc}")
            finally:
                self._is_playing = False
                self._last_play_end = time.monotonic()
                self._queue.task_done()
