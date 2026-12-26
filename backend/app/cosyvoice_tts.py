from __future__ import annotations

import io
import json
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
import wave
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional

import dashscope
from dashscope.audio.tts_v2 import AudioFormat, ResultCallback, SpeechSynthesizer, VoiceEnrollmentService
from dashscope.utils.oss_utils import OssUtils

from .config import COSYVOICE_PRESET_VOICES, PROJECT_ROOT, get_cosyvoice_settings

DATA_DIR = PROJECT_ROOT / "backend" / "data"
VOICES_JSON_PATH = DATA_DIR / "cloned_voices.json"
SAMPLES_DIR = DATA_DIR / "voice_samples"

_LANG_HINTS: Dict[str, str] = {
    "en": "en",
    "es": "es",
    "ja": "ja",
    "th": "th",
    "vi": "vi",
    "id": "id",
}


_PRESET_MODEL_MAP: Dict[str, str] = {
    p["id"]: p.get("model", "cosyvoice-v3-flash") for p in COSYVOICE_PRESET_VOICES
}

_EMOTION_PROSODY: Dict[str, tuple[float, float]] = {
    "happy": (1.05, 1.05),
    "excited": (1.05, 1.05),
    "surprised": (1.04, 1.08),
    "angry": (1.08, 0.98),
    "sad": (0.94, 0.96),
    "question": (1.02, 1.04),
    "neutral": (1.0, 1.0),
}


def _emotion_prosody(emotion_code: Optional[str]) -> tuple[float, float]:
    return _EMOTION_PROSODY.get((emotion_code or "neutral").strip().lower(), (1.0, 1.0))


def _format_dashscope_error(exc: Exception) -> str:
    msg = str(exc)
    if "Arrearage" in msg or "overdue-payment" in msg:
        return (
            "阿里云百炼账号当前余额不足或已欠费（Arrearage），"
            "请前往阿里云费用中心充值（例如充值 10 元）后约 1 分钟再试。"
        )
    return msg


def _parse_rate_to_speed(rate: str) -> float:
    raw = (rate or "").strip().replace("%", "")
    try:
        pct = float(raw)
    except ValueError:
        return 1.0
    speed = 1.0 + pct / 100.0
    return max(0.5, min(2.0, speed))


def _sanitize_prefix(name: str) -> str:
    ascii_only = re.sub(r"[^a-z0-9]", "", (name or "").lower())
    if not ascii_only:
        return f"v{uuid.uuid4().hex[:7]}"
    return ascii_only[:10]


def convert_to_24k_mono_wav(
    raw_bytes: bytes, dest_path: Path, filename_hint: str = "recording.webm"
) -> float:
    """Normalize uploaded/recorded audio into 24kHz 16-bit mono WAV using ffmpeg."""
    if not raw_bytes or len(raw_bytes) < 512:
        raise ValueError("音频文件为空或时长过短，请重新录制 10~15 秒语音。")

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("系统未找到 ffmpeg，无法转码录音文件为 24kHz WAV。")

    suffix = Path(filename_hint or "recording.webm").suffix.lower()
    if not re.fullmatch(r"\.[a-z0-9]{1,8}", suffix):
        suffix = ".webm"

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_root = Path(tmpdir)
        in_path = tmp_root / f"input{suffix}"
        out_path = tmp_root / "output.wav"
        in_path.write_bytes(raw_bytes)

        proc = subprocess.run(
            [
                ffmpeg_bin,
                "-y",
                "-i",
                str(in_path),
                "-ac",
                "1",
                "-ar",
                "24000",
                "-sample_fmt",
                "s16",
                str(out_path),
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if proc.returncode != 0 or not out_path.is_file():
            err_tail = (proc.stderr or proc.stdout or "").strip()[-300:]
            raise ValueError(f"音频转码失败，请确认格式正确 ({err_tail})")

        wav_bytes = out_path.read_bytes()

    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        frames = wf.getnframes()
        rate = wf.getframerate() or 24000
        duration = frames / float(rate)

    if duration < 1.0:
        raise ValueError(f"有效语音时长仅 {duration:.1f} 秒，请录制至少 5~15 秒清晰人声。")

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    dest_path.write_bytes(wav_bytes)
    return round(duration, 2)


class CosyVoiceManager:
    """Manages Aliyun Bailian CosyVoice 10s voice cloning, persistence, and synthesis."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        SAMPLES_DIR.mkdir(parents=True, exist_ok=True)

    def _read_store(self) -> List[dict]:
        if not VOICES_JSON_PATH.is_file():
            return []
        try:
            data = json.loads(VOICES_JSON_PATH.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def _write_store(self, items: List[dict]) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        VOICES_JSON_PATH.write_text(
            json.dumps(items, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def list_cloned_voices(self) -> List[dict]:
        with self._lock:
            return list(self._read_store())

    def get_voice_record(self, voice_id_or_item_id: str) -> Optional[dict]:
        key = (voice_id_or_item_id or "").strip()
        if not key:
            return None
        with self._lock:
            for item in self._read_store():
                if item.get("voice_id") == key or item.get("id") == key:
                    return dict(item)
        return None

    def bind_voice(
        self, name: str, voice_id: str, target_model: Optional[str] = None
    ) -> dict:
        clean_name = (name or "").strip()
        clean_vid = (voice_id or "").strip()
        if not clean_name:
            raise ValueError("请输入音色名称（例如：主播张姐声音）。")
        if not clean_vid:
            raise ValueError("请输入阿里云百炼生成的 voice_id。")

        cfg = get_cosyvoice_settings()
        model = (target_model or cfg["model"] or "cosyvoice-v2").strip()
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        with self._lock:
            items = self._read_store()
            for item in items:
                if item.get("voice_id") == clean_vid:
                    item["name"] = clean_name
                    item["model"] = model
                    item["updated_at"] = now_str
                    self._write_store(items)
                    return dict(item)

            record = {
                "id": uuid.uuid4().hex[:10],
                "name": clean_name,
                "voice_id": clean_vid,
                "model": model,
                "source": "bind",
                "sample_file": None,
                "created_at": now_str,
            }
            items.insert(0, record)
            self._write_store(items)
            return dict(record)

    def clone_voice(
        self,
        name: str,
        audio_url: Optional[str] = None,
        file_bytes: Optional[bytes] = None,
        filename: Optional[str] = None,
        target_model: Optional[str] = None,
    ) -> dict:
        clean_name = (name or "").strip()
        if not clean_name:
            raise ValueError("请先填写主播音色名称。")

        cfg = get_cosyvoice_settings()
        model = (target_model or cfg["model"] or "cosyvoice-v2").strip()
        item_id = uuid.uuid4().hex[:10]
        prefix = _sanitize_prefix(clean_name)

        sample_file: Optional[str] = None
        duration_sec: Optional[float] = None
        if file_bytes:
            sample_file = f"{item_id}.wav"
            dest_path = SAMPLES_DIR / sample_file
            duration_sec = convert_to_24k_mono_wav(
                file_bytes, dest_path, filename_hint=filename or "recording.webm"
            )

        resolved_url = (audio_url or "").strip()
        if not resolved_url and cfg["public_base_url"] and sample_file:
            base = cfg["public_base_url"].rstrip("/")
            resolved_url = f"{base}/api/voices/samples/{sample_file}"

        if not cfg["api_key"]:
            sample_hint = (
                f"录音已规范化保存为 {sample_file}（{duration_sec}s, 24kHz 单声道 WAV）。"
                if sample_file
                else ""
            )
            raise ValueError(
                f"尚未配置 DASHSCOPE_API_KEY（请前往阿里云百炼控制台申请后填入 .env）。"
                f"{sample_hint} 若您已在百炼控制台创建好音色，也可直接切换「绑定已有音色 ID」使用。"
            )

        if not resolved_url and sample_file:
            local_wav = SAMPLES_DIR / sample_file
            with tempfile.TemporaryDirectory() as tmpdir:
                ascii_wav = Path(tmpdir) / f"voice_{item_id}.wav"
                shutil.copy2(local_wav, ascii_wav)
                try:
                    resolved_url, _ = OssUtils.upload(
                        model="voice-enrollment",
                        file_path=str(ascii_wav),
                        api_key=cfg["api_key"],
                    )
                except Exception as exc:
                    raise RuntimeError(f"上传录音到百炼临时云存储失败: {_format_dashscope_error(exc)}")

        if not resolved_url:
            raise ValueError("请先录制/上传一段 10~15 秒人声，或填写公网音频链接。")

        dashscope.api_key = cfg["api_key"]
        svc_headers = (
            {"X-DashScope-OssResourceResolve": "enable"}
            if resolved_url.startswith("oss://")
            else None
        )
        service = VoiceEnrollmentService(api_key=cfg["api_key"], headers=svc_headers)
        try:
            voice_id = service.create_voice(
                target_model=model,
                prefix=prefix,
                url=resolved_url,
                language_hints=["zh"],
            )
        except Exception as exc:
            err_msg = _format_dashscope_error(exc)
            if "Arrearage" in str(exc) or "overdue-payment" in str(exc):
                raise ValueError(err_msg)
            raise RuntimeError(f"百炼声音克隆失败: {err_msg}")

        if not voice_id:
            raise RuntimeError("阿里云百炼未返回有效的 voice_id，请检查音频链接是否可用。")

        record = {
            "id": item_id,
            "name": clean_name,
            "voice_id": voice_id,
            "model": model,
            "prefix": prefix,
            "source": "api",
            "source_url": resolved_url,
            "sample_file": sample_file,
            "duration_sec": duration_sec,
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        with self._lock:
            items = self._read_store()
            items.insert(0, record)
            self._write_store(items)
        return dict(record)

    def delete_voice(self, item_id: str) -> Optional[dict]:
        key = (item_id or "").strip()
        removed: Optional[dict] = None
        with self._lock:
            items = self._read_store()
            kept: List[dict] = []
            for item in items:
                if item.get("id") == key or item.get("voice_id") == key:
                    removed = item
                else:
                    kept.append(item)
            if removed is None:
                return None
            self._write_store(kept)

        sample_file = removed.get("sample_file")
        if sample_file:
            sample_path = SAMPLES_DIR / Path(sample_file).name
            if sample_path.is_file():
                try:
                    sample_path.unlink()
                except OSError:
                    pass

        cfg = get_cosyvoice_settings()
        if cfg["api_key"] and removed.get("source") == "api" and removed.get("voice_id"):
            try:
                dashscope.api_key = cfg["api_key"]
                VoiceEnrollmentService(api_key=cfg["api_key"]).delete_voice(removed["voice_id"])
            except Exception:
                pass
        return removed

    def sync_remote_voices(self) -> List[dict]:
        cfg = get_cosyvoice_settings()
        api_key = cfg["api_key"]
        if not api_key:
            raise ValueError("尚未配置 DASHSCOPE_API_KEY，无法从阿里云百炼同步音色。")

        dashscope.api_key = api_key
        service = VoiceEnrollmentService(api_key=api_key)
        remote_list = service.list_voices(page_index=0, page_size=50) or []

        with self._lock:
            items = self._read_store()
            existing_vids = {item.get("voice_id") for item in items}
            now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            added = False

            for remote in remote_list:
                if not isinstance(remote, dict):
                    continue
                vid = (remote.get("voice_id") or "").strip()
                status = (remote.get("status") or "").strip().upper()
                if not vid or (status and status != "OK"):
                    continue
                if vid in existing_vids:
                    continue
                target_model = (
                    remote.get("target_model") or cfg["model"] or "cosyvoice-v3-flash"
                ).strip()
                items.insert(
                    0,
                    {
                        "id": uuid.uuid4().hex[:10],
                        "name": vid,
                        "voice_id": vid,
                        "model": target_model,
                        "source": "cloud_sync",
                        "sample_file": None,
                        "created_at": remote.get("gmt_create") or now_str,
                    },
                )
                existing_vids.add(vid)
                added = True

            if added:
                self._write_store(items)
            return list(items)

    def synthesize_wav_bytes(
        self,
        text: str,
        voice_id: str,
        rate: str = "+5%",
        emotion_code: Optional[str] = None,
        target_lang: str = "en",
        model: Optional[str] = None,
    ) -> bytes:
        cfg = get_cosyvoice_settings()
        api_key = cfg["api_key"]
        if not api_key:
            raise RuntimeError(
                "尚未配置 DASHSCOPE_API_KEY。请在根目录 .env 填入阿里云百炼 API Key 后重启后端，"
                "或将顶部「合成」切回「Kokoro GPU 拟人」继续使用免费本地语音。"
            )

        use_voice = (voice_id or "").strip() or COSYVOICE_PRESET_VOICES[0]["id"]
        record = self.get_voice_record(use_voice)
        preset_model = _PRESET_MODEL_MAP.get(use_voice)
        use_model = (
            model
            or (record.get("model") if record else None)
            or preset_model
            or cfg["model"]
            or "cosyvoice-v3-flash"
        ).strip()

        base_speed = _parse_rate_to_speed(rate)
        rate_mul, pitch_rate = _emotion_prosody(emotion_code)
        final_speed = max(0.5, min(2.0, round(base_speed * rate_mul, 3)))
        lang_hint = _LANG_HINTS.get((target_lang or "en").lower(), "en")

        dashscope.api_key = api_key
        synthesizer = SpeechSynthesizer(
            model=use_model,
            voice=use_voice,
            format=AudioFormat.WAV_24000HZ_MONO_16BIT,
            speech_rate=final_speed,
            pitch_rate=pitch_rate,
            language_hints=[lang_hint],
        )
        try:
            audio = synthesizer.call(text)
        except Exception as exc:
            raise RuntimeError(_format_dashscope_error(exc))
        if not isinstance(audio, (bytes, bytearray)) or len(audio) < 44:
            raise RuntimeError("百炼 CosyVoice 未返回有效音频数据。")
        return bytes(audio)

    def create_stream_session(
        self,
        voice_id: str,
        rate: str = "+5%",
        emotion_code: Optional[str] = None,
        target_lang: str = "en",
        model: Optional[str] = None,
        on_first_chunk: Optional[Callable[[], None]] = None,
        on_chunk: Optional[Callable[[bytes], None]] = None,
    ) -> "CosyVoiceStreamSession":
        cfg = get_cosyvoice_settings()
        api_key = cfg["api_key"]
        if not api_key:
            raise RuntimeError(
                "尚未配置 DASHSCOPE_API_KEY。请在根目录 .env 填入阿里云百炼 API Key 后重启后端，"
                "或将顶部「合成」切回「Kokoro GPU 拟人」继续使用免费本地语音。"
            )

        use_voice = (voice_id or "").strip() or COSYVOICE_PRESET_VOICES[0]["id"]
        record = self.get_voice_record(use_voice)
        preset_model = _PRESET_MODEL_MAP.get(use_voice)
        use_model = (
            model
            or (record.get("model") if record else None)
            or preset_model
            or cfg["model"]
            or "cosyvoice-v3-flash"
        ).strip()

        base_speed = _parse_rate_to_speed(rate)
        rate_mul, pitch_rate = _emotion_prosody(emotion_code)
        final_speed = max(0.5, min(2.0, round(base_speed * rate_mul, 3)))
        lang_hint = _LANG_HINTS.get((target_lang or "en").lower(), "en")

        return CosyVoiceStreamSession(
            api_key=api_key,
            model=use_model,
            voice_id=use_voice,
            speech_rate=final_speed,
            pitch_rate=pitch_rate,
            lang_hint=lang_hint,
            on_first_chunk=on_first_chunk,
            on_chunk=on_chunk,
        )


def pcm_bytes_to_wav_bytes(pcm_bytes: bytes, sample_rate: int = 24000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


class CosyVoiceStreamSession:
    """Bidirectional streaming TTS session for ultra-low-latency CosyVoice playback."""

    def __init__(
        self,
        api_key: str,
        model: str,
        voice_id: str,
        speech_rate: float,
        pitch_rate: float,
        lang_hint: str,
        on_first_chunk: Optional[Callable[[], None]] = None,
        on_chunk: Optional[Callable[[bytes], None]] = None,
    ) -> None:
        self.pcm_queue: queue.Queue = queue.Queue()
        self.collected_pcm: List[bytes] = []
        self.error: Optional[str] = None
        self.first_chunk_perf: Optional[float] = None
        self._on_first_chunk = on_first_chunk
        self._on_chunk = on_chunk
        self._sentinel_sent = False
        self._aborted = False
        self._synth_lock = threading.Lock()
        self._state_lock = threading.Lock()

        dashscope.api_key = api_key
        session = self

        class _Callback(ResultCallback):
            def on_data(self, data: bytes) -> None:
                if not data or session._aborted:
                    return
                session.collected_pcm.append(data)
                session.pcm_queue.put(data)
                if session._on_chunk is not None:
                    try:
                        session._on_chunk(data)
                    except Exception:
                        pass
                notify = False
                with session._state_lock:
                    if session.first_chunk_perf is None:
                        session.first_chunk_perf = time.perf_counter()
                        notify = True
                if notify and session._on_first_chunk is not None:
                    try:
                        session._on_first_chunk()
                    except Exception:
                        pass

            def on_complete(self) -> None:
                session._push_sentinel()

            def on_error(self, message: str) -> None:
                session.error = _format_dashscope_error(RuntimeError(message))
                session._push_sentinel()

            def on_close(self) -> None:
                session._push_sentinel()

        self._synth = SpeechSynthesizer(
            model=model,
            voice=voice_id,
            format=AudioFormat.PCM_24000HZ_MONO_16BIT,
            speech_rate=speech_rate,
            pitch_rate=pitch_rate,
            language_hints=[lang_hint],
            callback=_Callback(),
        )

    def _push_sentinel(self) -> None:
        with self._state_lock:
            if not self._sentinel_sent:
                self._sentinel_sent = True
                self.pcm_queue.put(None)

    def preopen(self) -> None:
        with self._synth_lock:
            if self._aborted:
                return
            try:
                if getattr(self._synth, "_is_first", False):
                    self._synth._is_first = False
                    self._synth._SpeechSynthesizer__start_stream()
            except Exception:
                # Fallback: let the first streaming_call open the WebSocket normally
                self._synth._is_first = True

    def feed(self, text_delta: str) -> None:
        if not text_delta or self._aborted:
            return
        cleaned = text_delta.replace('"', "")
        if not cleaned:
            return
        with self._synth_lock:
            if self._aborted:
                return
            self._synth.streaming_call(cleaned)

    def finish(self) -> bytes:
        try:
            with self._synth_lock:
                if not self._aborted and not getattr(self._synth, "_is_first", True):
                    self._synth.streaming_complete()
        except Exception as exc:
            if not self.error:
                self.error = _format_dashscope_error(exc)
        finally:
            self._push_sentinel()

        pcm_data = b"".join(self.collected_pcm)
        if self.error and not pcm_data:
            raise RuntimeError(self.error)
        if not pcm_data:
            raise RuntimeError("百炼 CosyVoice 流式合成未返回有效音频数据。")
        return pcm_bytes_to_wav_bytes(pcm_data, sample_rate=24000)

    def abort(self) -> None:
        self._aborted = True
        self._push_sentinel()
