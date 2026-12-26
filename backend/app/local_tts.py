from __future__ import annotations

import io
import os
import threading
import wave
from pathlib import Path
from typing import Dict, Optional, Tuple

import espeakng_loader
import numpy as np
import onnxruntime as ort
from kokoro_onnx import EspeakConfig, Kokoro
from phonemizer.backend.espeak.wrapper import EspeakWrapper

from .audio_devices import pcm_float32_to_wav_bytes

_CUDA_PRELOADED = False
_ESPEAK_PATCHED = False

KOKORO_VOICE_MAP: Dict[str, Tuple[str, str]] = {
    "en-US-JennyNeural": ("af_heart", "en-us"),
    "en-US-AriaNeural": ("af_bella", "en-us"),
    "en-US-GuyNeural": ("am_michael", "en-us"),
    "en-GB-SoniaNeural": ("bf_emma", "en-gb"),
    "es-MX-DaliaNeural": ("ef_dora", "es"),
    "es-MX-JorgeNeural": ("em_alex", "es"),
    "es-ES-ElviraNeural": ("ef_dora", "es"),
}

KOKORO_LANG_DEFAULTS: Dict[str, Tuple[str, str]] = {
    "en": ("af_heart", "en-us"),
    "es": ("ef_dora", "es"),
}


def _safe_ascii_path(target: Path) -> str:
    """Use relative path when possible so Windows C/C++ extensions avoid non-ASCII parent dirs."""
    try:
        return os.path.relpath(target.resolve(), Path.cwd().resolve())
    except ValueError:
        return str(target)


def _patch_espeak_wrapper_for_non_ascii_cwd() -> None:
    global _ESPEAK_PATCHED
    if _ESPEAK_PATCHED:
        return
    _ESPEAK_PATCHED = True
    orig_getter = EspeakWrapper.data_path.fget

    def _safe_data_path(self):
        if self._ESPEAK_DATA_PATH:
            p = Path(self._ESPEAK_DATA_PATH)
            if p.is_dir():
                return p
        return orig_getter(self)

    EspeakWrapper.data_path = property(_safe_data_path)


def _preload_cuda_dlls() -> None:
    global _CUDA_PRELOADED
    if _CUDA_PRELOADED:
        return
    _CUDA_PRELOADED = True
    try:
        ort.preload_dlls()
    except Exception:
        pass
    try:
        nvidia_root = Path(ort.__file__).parents[1] / "nvidia"
        if nvidia_root.is_dir():
            for bin_dir in nvidia_root.glob("*/bin"):
                if hasattr(os, "add_dll_directory"):
                    os.add_dll_directory(str(bin_dir))
                os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")
    except Exception:
        pass


def _parse_rate_to_speed(rate: str) -> float:
    raw = (rate or "").strip().replace("%", "")
    try:
        pct = float(raw)
        speed = 1.0 + pct / 100.0
    except ValueError:
        speed = 1.05
    return max(0.8, min(1.35, speed))


class LocalKokoroTTS:
    """GPU-accelerated human-like neural TTS powered by Kokoro-82M v1.0 ONNX."""

    def __init__(self, model_dir: Path, num_threads: int = 6) -> None:
        self.model_dir = Path(model_dir)
        self.model_path = self.model_dir / "kokoro-v1.0.onnx"
        self.voices_path = self.model_dir / "voices-v1.0.bin"
        self.num_threads = max(1, int(num_threads))
        self._kokoro: Optional[Kokoro] = None
        self._load_lock = threading.Lock()
        self._infer_lock = threading.Lock()
        self.active_provider = "未加载"

    def is_model_present(self) -> bool:
        try:
            return (
                self.model_path.is_file()
                and self.voices_path.is_file()
                and self.model_path.stat().st_size > 50_000_000
            )
        except OSError:
            return False

    def supports_lang(self, lang_code: str) -> bool:
        return lang_code in KOKORO_LANG_DEFAULTS and self.is_model_present()

    def ensure_default_loaded(self) -> None:
        if self._kokoro is not None:
            return
        with self._load_lock:
            if self._kokoro is not None:
                return
            if not self.is_model_present():
                raise RuntimeError(f"本地 Kokoro TTS 模型文件不完整: {self.model_dir}")

            _preload_cuda_dlls()
            _patch_espeak_wrapper_for_non_ascii_cwd()

            sess_opts = ort.SessionOptions()
            sess_opts.log_severity_level = 3
            sess_opts.intra_op_num_threads = self.num_threads

            model_rel = _safe_ascii_path(self.model_path)
            voices_rel = _safe_ascii_path(self.voices_path)
            lib_rel = _safe_ascii_path(Path(espeakng_loader.get_library_path()))
            data_rel = _safe_ascii_path(Path(espeakng_loader.get_data_path()))

            sess = ort.InferenceSession(
                model_rel,
                sess_options=sess_opts,
                providers=["CUDAExecutionProvider", "CPUExecutionProvider"],
            )
            providers = sess.get_providers()
            self.active_provider = (
                "GPU (CUDA)" if providers and providers[0] == "CUDAExecutionProvider" else "CPU"
            )
            kokoro = Kokoro.from_session(
                sess,
                voices_rel,
                espeak_config=EspeakConfig(lib_path=lib_rel, data_path=data_rel),
            )
            # Warm up GPU kernels so first live utterance has zero JIT stall
            kokoro.create("Hi.", voice="af_heart", speed=1.05, lang="en-us")
            self._kokoro = kokoro

    def _resolve_voice(self, lang_code: str, voice_id: str) -> Tuple[str, str]:
        mapped = KOKORO_VOICE_MAP.get(voice_id or "")
        if mapped:
            return mapped
        return KOKORO_LANG_DEFAULTS.get(lang_code, ("af_heart", "en-us"))

    def synthesize_wav_bytes(
        self, text: str, lang_code: str, voice_id: str, rate: str = "+5%"
    ) -> bytes:
        if lang_code not in KOKORO_LANG_DEFAULTS:
            raise RuntimeError(f"语种 {lang_code} 暂不支持本地 Kokoro TTS。")
        self.ensure_default_loaded()
        kokoro_voice, kokoro_lang = self._resolve_voice(lang_code, voice_id)
        speed = _parse_rate_to_speed(rate)

        with self._infer_lock:
            samples, sr = self._kokoro.create(
                text, voice=kokoro_voice, speed=speed, lang=kokoro_lang
            )

        arr = np.asarray(samples, dtype=np.float32)
        if arr.size == 0:
            raise RuntimeError("Kokoro TTS 生成空音频。")
        return pcm_float32_to_wav_bytes(arr, sample_rate=int(sr))


# Alias for backward compatibility
LocalPiperTTS = LocalKokoroTTS
