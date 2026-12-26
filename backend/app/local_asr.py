from __future__ import annotations

import io
import re
import threading
import wave
from pathlib import Path
from typing import Dict, Optional

import numpy as np
import sherpa_onnx

_TAG_PATTERN = re.compile(r"<\|[^|]+\|>")


def _parse_emotion(
    raw_emotion: str,
    raw_event: str,
    raw_text: str,
    clean_text: str,
) -> Dict[str, Optional[str]]:
    """Map SenseVoice emotion/event tags and punctuation cues to structured prosody metadata."""
    combined = f"{raw_emotion} {raw_event} {raw_text}".upper()

    if "HAPPY" in combined or "LAUGHTER" in combined:
        return {
            "code": "happy",
            "label": "😊 开心热情",
            "llm_tone_hint": "Speaker sounds upbeat, cheerful, and warm.",
            "tts_instruction": "Speak in an upbeat, warm, enthusiastic tone.",
        }
    if "SURPRISED" in combined:
        return {
            "code": "surprised",
            "label": "😮 惊喜高能",
            "llm_tone_hint": "Speaker sounds genuinely surprised and excited.",
            "tts_instruction": "Speak with genuine excitement and surprise.",
        }
    if "ANGRY" in combined:
        return {
            "code": "angry",
            "label": "😠 急促强调",
            "llm_tone_hint": "Speaker sounds emphatic, urgent, and intense.",
            "tts_instruction": "Speak with strong emphasis and urgency.",
        }
    if "SAD" in combined:
        return {
            "code": "sad",
            "label": "😔 温柔真诚",
            "llm_tone_hint": "Speaker sounds gentle, sincere, and empathetic.",
            "tts_instruction": "Speak in a gentle, calm, sincere tone.",
        }

    stripped = clean_text.strip()
    if stripped.endswith("?") or stripped.endswith("？"):
        return {
            "code": "question",
            "label": "❓ 疑问互动",
            "llm_tone_hint": "Speaker is asking an engaging conversational question.",
            "tts_instruction": "Speak with a natural curious, conversational questioning tone.",
        }
    if "!" in stripped or "！" in stripped:
        return {
            "code": "excited",
            "label": "🔥 热情强调",
            "llm_tone_hint": "Speaker sounds energetic and expressive.",
            "tts_instruction": "Speak in an energetic, expressive tone.",
        }

    return {
        "code": "neutral",
        "label": "🙂 自然口语",
        "llm_tone_hint": None,
        "tts_instruction": None,
    }


class LocalSenseVoiceASR:
    """Offline Chinese/multilingual ASR powered by sherpa-onnx + SenseVoiceSmall INT8."""

    def __init__(self, model_dir: Path, num_threads: int = 4) -> None:
        self.model_dir = Path(model_dir)
        self.model_path = self.model_dir / "model.int8.onnx"
        self.tokens_path = self.model_dir / "tokens.txt"
        self.num_threads = max(1, int(num_threads))
        self._recognizer = None
        self._lock = threading.Lock()

    def is_model_present(self) -> bool:
        try:
            return (
                self.model_path.is_file()
                and self.tokens_path.is_file()
                and self.model_path.stat().st_size > 10_000_000
            )
        except OSError:
            return False

    def ensure_loaded(self) -> None:
        if self._recognizer is not None:
            return
        with self._lock:
            if self._recognizer is not None:
                return
            if not self.is_model_present():
                raise RuntimeError(
                    f"本地 SenseVoice 模型文件不完整，请检查目录: {self.model_dir}"
                )
            self._recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
                model=str(self.model_path),
                tokens=str(self.tokens_path),
                language="zh",
                use_itn=True,
                num_threads=self.num_threads,
                provider="cpu",
            )

    def transcribe_wav_with_emotion(self, wav_bytes: bytes) -> Dict[str, Optional[str]]:
        self.ensure_loaded()
        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            sample_rate = wf.getframerate()
            n_channels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            frames = wf.readframes(wf.getnframes())

        if sampwidth != 2:
            raise ValueError(f"Unsupported WAV sample width: {sampwidth}")

        pcm = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
        if n_channels > 1:
            pcm = pcm.reshape(-1, n_channels).mean(axis=1)

        stream = self._recognizer.create_stream()
        stream.accept_waveform(sample_rate, pcm)
        self._recognizer.decode_stream(stream)
        result = stream.result
        raw_text = getattr(result, "text", "") or ""
        raw_emotion = getattr(result, "emotion", "") or ""
        raw_event = getattr(result, "event", "") or ""
        clean_text = _TAG_PATTERN.sub("", raw_text).strip()
        meta = _parse_emotion(raw_emotion, raw_event, raw_text, clean_text)
        return {
            "text": clean_text,
            "emotion": meta["code"],
            "emotion_label": meta["label"],
            "llm_tone_hint": meta["llm_tone_hint"],
            "tts_instruction": meta["tts_instruction"],
            "raw_emotion": raw_emotion,
            "raw_event": raw_event,
        }

    def transcribe_wav_bytes(self, wav_bytes: bytes) -> str:
        return self.transcribe_wav_with_emotion(wav_bytes)["text"] or ""
