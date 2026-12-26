from __future__ import annotations

import asyncio
import base64
import io
import re
import time
import uuid
import wave
from datetime import datetime
from pathlib import Path
from typing import Awaitable, Callable, Dict, List, Optional, Tuple

import aiohttp
import edge_tts
from openai import AsyncOpenAI

from .audio_devices import PlaybackWorker
from .config import (
    COSYVOICE_PRESET_VOICES,
    HotkeyItem,
    LANGUAGE_NAMES,
    ProductKnowledge,
    RuntimeConfig,
    get_asr_settings,
    get_deepseek_settings,
    get_fast_llm_settings,
    get_groq_settings,
    get_tts_settings,
)
from .cosyvoice_tts import CosyVoiceManager
from .local_asr import LocalSenseVoiceASR
from .local_tts import LocalKokoroTTS

BroadcastFn = Callable[[dict], Awaitable[None]]

HALLUCINATION_PHRASES = {
    "谢谢观看",
    "谢谢大家",
    "感谢观看",
    "请不吝点赞",
    "订阅我的频道",
    "字幕由",
    "由amara.org提供",
    "thank you for watching",
    "thanks for watching",
    "bye",
    "you",
}


def _contains_chinese(text: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", text))


def _norm_for_echo(text: str) -> str:
    return re.sub(r"[\s\W_]+", "", text.lower())


def _is_valid_transcript(text: str) -> bool:
    cleaned = text.strip()
    if not cleaned:
        return False
    # Ignore punctuation/whitespace-only transcripts
    stripped = re.sub(r"[\s\W_]+", "", cleaned)
    if not stripped:
        return False
    lowered = cleaned.lower().strip(".!?,。！？， ")
    if lowered in HALLUCINATION_PHRASES:
        return False
    if any(p in lowered for p in ("字幕由", "amara.org", "请不吝点赞", "subscribe")):
        return False
    # Host always speaks Chinese; pure foreign-language pickup is speaker/phone echo
    if not _contains_chinese(cleaned):
        return False
    return True


_STRONG_PUNCT = ("。", "！", "？", "!", "?", ".", "；", ";", "\n")
_SOFT_PUNCT = ("，", ",", "、")


def _clean_translation_output(text: str) -> str:
    cleaned = text.strip()
    if (cleaned.startswith('"') and cleaned.endswith('"')) or (
        cleaned.startswith("'") and cleaned.endswith("'")
    ):
        cleaned = cleaned[1:-1].strip()
    return cleaned


def _has_speakable_content(text: str) -> bool:
    return bool(re.sub(r"[\s\W_]+", "", text))


def _concat_audio_parts(parts: List[bytes]) -> bytes:
    if len(parts) == 1:
        return parts[0]
    if all(p[:4] == b"RIFF" for p in parts):
        frames_list: List[bytes] = []
        sr = 22050
        n_ch = 1
        sampwidth = 2
        for idx, p in enumerate(parts):
            with wave.open(io.BytesIO(p), "rb") as wf:
                if idx == 0:
                    sr = wf.getframerate()
                    n_ch = wf.getnchannels()
                    sampwidth = wf.getsampwidth()
                frames_list.append(wf.readframes(wf.getnframes()))
        buf = io.BytesIO()
        with wave.open(buf, "wb") as out:
            out.setnchannels(n_ch)
            out.setsampwidth(sampwidth)
            out.setframerate(sr)
            out.writeframes(b"".join(frames_list))
        return buf.getvalue()
    return b"".join(parts)


def _extract_ready_clause(buf: str, is_first_clause: bool) -> Tuple[str, str]:
    """Split off the earliest complete clause for concurrent TTS synthesis."""
    for idx, ch in enumerate(buf):
        if ch in _STRONG_PUNCT:
            if ch == ".":
                # Avoid splitting decimal numbers like $19.9
                if idx + 1 >= len(buf) or not buf[idx + 1].isspace():
                    continue
            candidate = buf[: idx + 1].strip()
            if len(candidate) >= 3 and _has_speakable_content(candidate):
                return candidate, buf[idx + 1 :]
        elif is_first_clause and ch in _SOFT_PUNCT:
            candidate = buf[: idx + 1].strip()
            if len(candidate) >= 8 and _has_speakable_content(candidate):
                return candidate, buf[idx + 1 :]
    return "", buf


class InterpretationPipeline:
    """Real-time ASR -> Live-Commerce LLM Translation -> Edge-TTS -> Virtual Audio Cable."""

    def __init__(
        self,
        config: RuntimeConfig,
        product_kb: ProductKnowledge,
        hotkeys: List[HotkeyItem],
        playback: PlaybackWorker,
        broadcast: BroadcastFn,
        cosyvoice: Optional[CosyVoiceManager] = None,
        remote_send: Optional[Callable[[str, dict], Awaitable[None]]] = None,
    ) -> None:
        self.config = config
        self.product_kb = product_kb
        self.hotkeys = hotkeys
        self.playback = playback
        self.broadcast = broadcast
        self.cosyvoice = cosyvoice or CosyVoiceManager()
        self.remote_send = remote_send

        self.utterances: List[dict] = []
        self.audio_cache: Dict[str, bytes] = {}
        self.hotkey_audio_cache: Dict[Tuple[str, str, str, str], bytes] = {}

        self._groq_client: Optional[AsyncOpenAI] = None
        self._groq_key_cached: str = ""
        self._deepseek_client: Optional[AsyncOpenAI] = None
        self._deepseek_key_cached: str = ""
        self._llm_clients: Dict[Tuple[str, str], AsyncOpenAI] = {}
        self._tts_connector: Optional[aiohttp.TCPConnector] = None

        asr_cfg = get_asr_settings()
        self.local_asr = LocalSenseVoiceASR(
            model_dir=Path(asr_cfg["local_model_dir"]),
            num_threads=int(asr_cfg["local_num_threads"]),
        )
        tts_cfg = get_tts_settings()
        self.local_tts = LocalKokoroTTS(
            model_dir=Path(tts_cfg["local_model_dir"]),
            num_threads=int(tts_cfg["local_num_threads"]),
        )
        self._context_history: List[Tuple[str, str]] = []
        self._recent_outputs: List[Tuple[float, str]] = []

    def clear_context(self) -> None:
        self._context_history.clear()
        self._recent_outputs.clear()

    def _remember_output(self, text: str) -> None:
        now = time.monotonic()
        norm = _norm_for_echo(text)
        if norm:
            self._recent_outputs.append((now, norm))
        self._recent_outputs = [(ts, t) for ts, t in self._recent_outputs if now - ts <= 10.0]

    def _is_recent_echo(self, transcript: str) -> bool:
        now = time.monotonic()
        norm = _norm_for_echo(transcript)
        if not norm:
            return True
        self._recent_outputs = [(ts, t) for ts, t in self._recent_outputs if now - ts <= 10.0]
        for _, prev in self._recent_outputs:
            if norm == prev or (len(norm) >= 3 and norm in prev):
                return True
        return False

    def _get_tts_connector(self) -> aiohttp.TCPConnector:
        if self._tts_connector is None or self._tts_connector.closed:
            self._tts_connector = aiohttp.TCPConnector(
                limit=10,
                ttl_dns_cache=600,
                keepalive_timeout=60,
            )
        return self._tts_connector

    async def close(self) -> None:
        if self._tts_connector is not None and not self._tts_connector.closed:
            await self._tts_connector.close()
            self._tts_connector = None
        for c in list(self._llm_clients.values()):
            try:
                await c.close()
            except Exception:
                pass
        self._llm_clients.clear()

    def warmup_local_asr(self) -> None:
        asr_cfg = get_asr_settings()
        if asr_cfg["provider"] == "local" and self.local_asr.is_model_present():
            self.local_asr.ensure_loaded()

    def warmup_local_models(self) -> None:
        self.warmup_local_asr()
        if self.config.tts_engine == "local" and self.local_tts.is_model_present():
            self.local_tts.ensure_default_loaded()

    def _get_groq_client(self) -> Tuple[AsyncOpenAI, str]:
        cfg = get_groq_settings()
        if not cfg["api_key"]:
            raise RuntimeError("未配置 GROQ_API_KEY，请在项目根目录 .env 文件中填入后重启后端服务。")
        if self._groq_client is None or self._groq_key_cached != cfg["api_key"]:
            self._groq_client = AsyncOpenAI(api_key=cfg["api_key"], base_url=cfg["base_url"])
            self._groq_key_cached = cfg["api_key"]
        return self._groq_client, cfg["model"]

    def _get_deepseek_client(self) -> Tuple[AsyncOpenAI, str]:
        cfg = get_deepseek_settings()
        if not cfg["api_key"]:
            raise RuntimeError("未配置 DEEPSEEK_API_KEY，请在项目根目录 .env 文件中填入后重启后端服务。")
        if self._deepseek_client is None or self._deepseek_key_cached != cfg["api_key"]:
            self._deepseek_client = AsyncOpenAI(api_key=cfg["api_key"], base_url=cfg["base_url"])
            self._deepseek_key_cached = cfg["api_key"]
        return self._deepseek_client, cfg["model"]

    def _get_llm_client(self, force_deepseek: bool = False) -> Tuple[AsyncOpenAI, str, Optional[dict], str]:
        cfg = get_fast_llm_settings()
        if force_deepseek or cfg["provider"] == "deepseek":
            client, model = self._get_deepseek_client()
            return client, model, None, "deepseek"

        api_key = str(cfg["api_key"] or "")
        base_url = str(cfg["base_url"] or "")
        model = str(cfg["model"] or "qwen-flash")
        if not api_key:
            client, ds_model = self._get_deepseek_client()
            return client, ds_model, None, "deepseek"

        cache_key = (base_url, api_key)
        client = self._llm_clients.get(cache_key)
        if client is None:
            client = AsyncOpenAI(api_key=api_key, base_url=base_url)
            self._llm_clients[cache_key] = client
        return client, model, cfg.get("extra_body"), "qwen"

    async def warmup_llm(self) -> None:
        try:
            client, model, extra_body, _ = self._get_llm_client()
            kwargs = {
                "model": model,
                "messages": [{"role": "user", "content": "hi"}],
                "max_tokens": 2,
            }
            if extra_body:
                kwargs["extra_body"] = extra_body
            await client.chat.completions.create(**kwargs)
        except Exception:
            pass

    async def _create_llm_stream(
        self, messages: List[dict], temperature: float, max_tokens: int = 100
    ):
        client, model, extra_body, provider = self._get_llm_client()
        kwargs = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }
        if extra_body:
            kwargs["extra_body"] = extra_body
        try:
            return await client.chat.completions.create(**kwargs)
        except Exception:
            if provider != "deepseek":
                ds_client, ds_model, _, _ = self._get_llm_client(force_deepseek=True)
                return await ds_client.chat.completions.create(
                    model=ds_model,
                    messages=messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    stream=True,
                )
            raise

    def _build_system_prompt(
        self, target_lang_code: str, llm_tone_hint: Optional[str] = None
    ) -> str:
        lang_name = LANGUAGE_NAMES.get(target_lang_code, "English")
        kb = self.product_kb
        kb_lines: List[str] = []
        if kb.product_name.strip():
            kb_lines.append(f"- Product / Topic Name: {kb.product_name.strip()}")
        if kb.price_promo.strip():
            kb_lines.append(f"- Price / Promo: {kb.price_promo.strip()}")
        if kb.selling_points.strip():
            kb_lines.append(f"- Key Terms / Specs: {kb.selling_points.strip()}")
        if kb.extra_notes.strip():
            kb_lines.append(f"- Notes: {kb.extra_notes.strip()}")

        ref_block = ""
        if kb_lines:
            ref_block = (
                "\n\n### Optional Terminology / Product Reference (ONLY use if the speaker explicitly mentions it; NEVER insert unprompted)\n"
                + "\n".join(kb_lines)
            )
        if llm_tone_hint:
            ref_block += (
                f"\n\n### Speaker Vocal Emotion\n"
                f"- {llm_tone_hint} Match this natural emotional energy in word choice and punctuation without adding unprompted content."
            )

        if self.config.translation_mode == "native":
            return (
                f"You are a charismatic, native-speaking simultaneous interpreter translating spoken Chinese "
                f"into natural, idiomatic, conversational {lang_name} as if you are a fluent native speaker "
                f"talking live on camera.\n"
                f"Rules:\n"
                f"1. Sound genuinely native and human: use natural contractions (I'm, you're, it's, that's, let's), "
                f"smooth spoken rhythm, and idiomatic phrasing instead of stiff textbook translation "
                f"(e.g., '今天随便聊聊天' -> 'Just hanging out and chatting with you guys today.').\n"
                f"2. STRICT FIDELITY: Stay 100% faithful to what the speaker actually said and keep the same brevity. "
                f"NEVER invent products, sales pitches, promotions, or extra facts the speaker didn't say "
                f"(e.g., '你好' -> 'Hey there!' or 'Hi!').\n"
                f"3. Use the recent conversation history so follow-up sentences connect smoothly without awkward repetition.\n"
                f"4. Output ONLY the pure spoken {lang_name} text ready for TTS. No quotes, no explanations, no markdown."
                f"{ref_block}"
            )

        if self.config.translation_mode == "faithful":
            return (
                f"You are an ultra-fast real-time simultaneous interpreter translating spoken Chinese into accurate spoken {lang_name}.\n"
                f"Rules:\n"
                f"1. Translate ONLY what the speaker actually said — faithfully, accurately, and concisely.\n"
                f"2. STRICTLY FORBIDDEN: Never invent greetings, sales pitches, promotions, product mentions, or extra sentences the speaker did not say.\n"
                f"3. Keep phrasing short and natural for low-latency TTS.\n"
                f"4. Output ONLY the pure {lang_name} spoken text. No quotes, no explanations, no markdown."
                f"{ref_block}"
            )

        return (
            f"You are a natural, energetic cross-border livestream host translating a Chinese speaker's words into spoken {lang_name}.\n"
            f"Rules:\n"
            f"1. Translate the speaker's actual intent into vivid, concise spoken {lang_name} suitable for TTS.\n"
            f"2. NEVER fabricate product pitches, prices, or extra promotions when the speaker only gives a greeting or casual remark.\n"
            f"3. Output ONLY the pure {lang_name} spoken text. No quotes, no explanations, no markdown."
            f"{ref_block}"
        )

    def _append_utterance(self, record: dict) -> None:
        self.utterances.append(record)
        if len(self.utterances) > 100:
            removed = self.utterances.pop(0)
            self.audio_cache.pop(removed["id"], None)

    def _store_audio_cache(self, utterance_id: str, mp3_bytes: bytes) -> None:
        self.audio_cache[utterance_id] = mp3_bytes
        if len(self.audio_cache) > 50:
            oldest_key = next(iter(self.audio_cache))
            if oldest_key != utterance_id:
                self.audio_cache.pop(oldest_key, None)

    def _make_record(
        self,
        source: str,
        status: str,
        original_text: str = "",
        translated_text: str = "",
        hotkey_key: Optional[str] = None,
    ) -> dict:
        return {
            "id": uuid.uuid4().hex[:12],
            "timestamp": datetime.now().strftime("%H:%M:%S"),
            "source": source,
            "hotkey_key": hotkey_key,
            "target_lang": self.config.target_lang,
            "voice": self.config.voice,
            "status": status,
            "original_text": original_text,
            "translated_text": translated_text,
            "emotion": None,
            "metrics": {"asr_ms": 0, "llm_ms": 0, "tts_ms": 0, "total_ms": 0},
            "audio_ready": False,
            "error": None,
        }

    async def _synthesize_edge_tts(self, text: str, voice: str, rate: str) -> bytes:
        communicate = edge_tts.Communicate(
            text=text,
            voice=voice,
            rate=rate,
            connector=self._get_tts_connector(),
            boundary="SentenceBoundary",
        )
        buf = io.BytesIO()
        async for chunk in communicate.stream():
            if chunk.get("type") == "audio":
                data = chunk.get("data")
                if data:
                    buf.write(data)
        audio_bytes = buf.getvalue()
        if not audio_bytes:
            raise RuntimeError("Edge-TTS 未返回有效音频数据，请检查网络连接或所选音色。")
        return audio_bytes

    def _resolve_cosyvoice_voice(self, voice: str) -> str:
        candidate = (voice or "").strip()
        if candidate and not candidate.endswith("Neural"):
            return candidate
        if self.config.cloned_voice_id:
            return self.config.cloned_voice_id
        cloned = self.cosyvoice.list_cloned_voices()
        if cloned:
            return cloned[0]["voice_id"]
        return COSYVOICE_PRESET_VOICES[0]["id"]

    async def _synthesize_tts(
        self,
        text: str,
        target_lang: str,
        voice: str,
        rate: str,
        emotion_code: Optional[str] = None,
    ) -> bytes:
        if self.config.tts_engine == "cosyvoice":
            voice_id = self._resolve_cosyvoice_voice(voice)
            rec = self.cosyvoice.get_voice_record(voice_id)
            voice_model = rec.get("model") if rec else None
            return await asyncio.to_thread(
                self.cosyvoice.synthesize_wav_bytes,
                text,
                voice_id,
                rate,
                emotion_code,
                target_lang,
                voice_model,
            )
        if self.config.tts_engine == "local" and self.local_tts.supports_lang(target_lang):
            return await asyncio.to_thread(
                self.local_tts.synthesize_wav_bytes, text, target_lang, voice, rate
            )
        return await self._synthesize_edge_tts(text, voice, rate)

    async def _send_remote_audio_file(
        self, client_id: str, utterance_id: str, audio_bytes: bytes
    ) -> None:
        if not self.remote_send or not client_id:
            return
        mime = "audio/wav" if audio_bytes[:4] == b"RIFF" else "audio/mpeg"
        await self.remote_send(
            client_id,
            {
                "type": "remote_audio_file",
                "utterance_id": utterance_id,
                "mime": mime,
                "audio_b64": base64.b64encode(audio_bytes).decode("ascii"),
            },
        )

    async def _enqueue_playback(
        self, record: dict, mp3_bytes: bytes, remote_client_id: Optional[str] = None
    ) -> None:
        if remote_client_id and self.remote_send:
            record["status"] = "playing"
            await self.broadcast({"type": "utterance_updated", "utterance": record})
            await self._send_remote_audio_file(remote_client_id, record["id"], mp3_bytes)
            record["status"] = "done"
            await self.broadcast({"type": "utterance_updated", "utterance": record})
            return

        async def _on_start() -> None:
            record["status"] = "playing"
            await self.broadcast({"type": "utterance_updated", "utterance": record})

        async def _on_done() -> None:
            record["status"] = "done"
            await self.broadcast({"type": "utterance_updated", "utterance": record})

        async def _on_error(msg: str) -> None:
            record["status"] = "error"
            record["error"] = msg
            await self.broadcast({"type": "utterance_updated", "utterance": record})
            await self.broadcast({"type": "error", "message": msg})

        await self.playback.enqueue(
            mp3_bytes=mp3_bytes,
            output_device_id=self.config.output_device_id,
            on_start=_on_start,
            on_done=_on_done,
            on_error=_on_error,
        )

    async def _translate_and_speak_cosyvoice_streaming(
        self,
        record: dict,
        asr_ms: int,
        llm_tone_hint: Optional[str] = None,
        emotion_code: Optional[str] = None,
        remote_client_id: Optional[str] = None,
    ) -> None:
        chinese_text = record["original_text"].strip()
        target_lang = self.config.target_lang
        voice_id = self._resolve_cosyvoice_voice(self.config.voice)
        tts_rate = self.config.tts_rate
        rec_meta = self.cosyvoice.get_voice_record(voice_id)
        voice_model = rec_meta.get("model") if rec_meta else None

        record["target_lang"] = target_lang
        record["voice"] = voice_id
        record["status"] = "translating"
        await self.broadcast({"type": "utterance_updated", "utterance": record})

        loop = asyncio.get_running_loop()
        t_llm_start = time.perf_counter()
        first_tok_ms = 0
        first_audio_event = asyncio.Event()
        use_remote = bool(remote_client_id and self.remote_send)

        def _on_remote_pcm(pcm_chunk: bytes) -> None:
            if not use_remote or not remote_client_id or not self.remote_send:
                return
            payload = {
                "type": "remote_audio_chunk",
                "utterance_id": record["id"],
                "sr": 24000,
                "pcm_b64": base64.b64encode(pcm_chunk).decode("ascii"),
            }
            try:
                loop.call_soon_threadsafe(asyncio.create_task, self.remote_send(remote_client_id, payload))
            except RuntimeError:
                pass

        session = self.cosyvoice.create_stream_session(
            voice_id=voice_id,
            rate=tts_rate,
            emotion_code=emotion_code,
            target_lang=target_lang,
            model=voice_model,
            on_first_chunk=lambda: loop.call_soon_threadsafe(first_audio_event.set),
            on_chunk=_on_remote_pcm if use_remote else None,
        )
        # Pre-open CosyVoice WebSocket in parallel while LLM generates token #1!
        preopen_task = asyncio.create_task(asyncio.to_thread(session.preopen))

        async def _on_stream_start() -> None:
            record["status"] = "playing"
            await self.broadcast({"type": "utterance_updated", "utterance": record})

        async def _on_stream_done() -> None:
            if record["status"] != "error":
                record["status"] = "done"
                await self.broadcast({"type": "utterance_updated", "utterance": record})

        async def _on_stream_error(msg: str) -> None:
            record["status"] = "error"
            record["error"] = msg
            await self.broadcast({"type": "utterance_updated", "utterance": record})
            await self.broadcast({"type": "error", "message": msg})

        async def _wait_and_enqueue_stream() -> None:
            await first_audio_event.wait()
            if session.error and not session.collected_pcm:
                return
            first_audio_ms = int((time.perf_counter() - t_llm_start) * 1000)
            llm_metric = first_tok_ms if first_tok_ms > 0 else first_audio_ms
            tts_metric = max(0, first_audio_ms - llm_metric)
            record["metrics"] = {
                "asr_ms": asr_ms,
                "llm_ms": llm_metric,
                "tts_ms": tts_metric,
                "total_ms": asr_ms + first_audio_ms,
            }
            if use_remote:
                record["status"] = "playing"
                await self.broadcast({"type": "utterance_updated", "utterance": record})
                return
            if record["status"] not in ("playing", "done", "error"):
                record["status"] = "queued"
            await self.broadcast({"type": "utterance_updated", "utterance": record})
            await self.playback.enqueue_stream(
                pcm_queue=session.pcm_queue,
                src_sr=24000,
                output_device_id=self.config.output_device_id,
                on_start=_on_stream_start,
                on_done=_on_stream_done,
                on_error=_on_stream_error,
            )

        enqueue_task = asyncio.create_task(_wait_and_enqueue_stream())

        try:
            messages: List[dict] = [
                {
                    "role": "system",
                    "content": self._build_system_prompt(target_lang, llm_tone_hint=llm_tone_hint),
                }
            ]
            for prev_zh, prev_fg in self._context_history[-5:]:
                messages.append({"role": "user", "content": prev_zh})
                messages.append({"role": "assistant", "content": prev_fg})
            messages.append({"role": "user", "content": chinese_text})

            temp = (
                0.35
                if self.config.translation_mode == "native"
                else (0.15 if self.config.translation_mode == "faithful" else 0.45)
            )
            stream = await self._create_llm_stream(messages, temperature=temp, max_tokens=100)

            full_chunks: List[str] = []
            first_token = True
            async for event in stream:
                delta = event.choices[0].delta.content if event.choices else None
                if not delta:
                    continue
                if first_token:
                    first_token = False
                    first_tok_ms = int((time.perf_counter() - t_llm_start) * 1000)
                    await preopen_task
                full_chunks.append(delta)
                record["translated_text"] = "".join(full_chunks)
                await self.broadcast(
                    {
                        "type": "utterance_delta",
                        "id": record["id"],
                        "translated_text": record["translated_text"],
                    }
                )
                await asyncio.to_thread(session.feed, delta)

            await preopen_task
            translated = _clean_translation_output("".join(full_chunks))
            if not translated:
                raise RuntimeError("翻译模型返回空译文。")
            record["translated_text"] = translated
            self._remember_output(translated)
            self._context_history.append((chinese_text, translated))
            if len(self._context_history) > 5:
                self._context_history.pop(0)

            wav_bytes = await asyncio.to_thread(session.finish)
            first_audio_event.set()
            await enqueue_task

            self._store_audio_cache(record["id"], wav_bytes)
            record["audio_ready"] = True
            if use_remote and record["status"] != "error":
                record["status"] = "done"
            await self.broadcast({"type": "utterance_updated", "utterance": record})
        except Exception as exc:
            session.abort()
            first_audio_event.set()
            if not preopen_task.done():
                preopen_task.cancel()
            if not enqueue_task.done():
                enqueue_task.cancel()
            record["status"] = "error"
            record["error"] = str(exc)
            await self.broadcast({"type": "utterance_updated", "utterance": record})
            await self.broadcast({"type": "error", "message": f"同传处理失败: {exc}"})

    async def _translate_and_speak(
        self,
        record: dict,
        asr_ms: int,
        llm_tone_hint: Optional[str] = None,
        emotion_code: Optional[str] = None,
        remote_client_id: Optional[str] = None,
    ) -> None:
        if self.config.tts_engine == "cosyvoice":
            await self._translate_and_speak_cosyvoice_streaming(
                record,
                asr_ms=asr_ms,
                llm_tone_hint=llm_tone_hint,
                emotion_code=emotion_code,
                remote_client_id=remote_client_id,
            )
            return
        chinese_text = record["original_text"].strip()
        target_lang = self.config.target_lang
        voice = self.config.voice
        tts_rate = self.config.tts_rate

        record["target_lang"] = target_lang
        record["voice"] = voice
        record["status"] = "translating"
        await self.broadcast({"type": "utterance_updated", "utterance": record})

        t_llm_start = time.perf_counter()
        llm_done_ms = 0
        clause_queue: asyncio.Queue = asyncio.Queue()
        pending_tts_tasks: List[asyncio.Task] = []
        mp3_parts: List[bytes] = []
        enqueued_count = 0
        played_count = 0
        all_clauses_enqueued = False

        async def _on_clause_start() -> None:
            if record["status"] != "playing":
                record["status"] = "playing"
                await self.broadcast({"type": "utterance_updated", "utterance": record})

        async def _on_clause_done() -> None:
            nonlocal played_count
            played_count += 1
            if all_clauses_enqueued and played_count >= enqueued_count and record["status"] != "error":
                record["status"] = "done"
                await self.broadcast({"type": "utterance_updated", "utterance": record})

        async def _on_clause_error(msg: str) -> None:
            record["status"] = "error"
            record["error"] = msg
            await self.broadcast({"type": "utterance_updated", "utterance": record})
            await self.broadcast({"type": "error", "message": msg})

        async def _consume_clauses() -> None:
            nonlocal enqueued_count, all_clauses_enqueued
            first_clause = True
            while True:
                item = await clause_queue.get()
                if item is None:
                    clause_queue.task_done()
                    break
                tts_task, t_tts_start, clause_llm_ms = item
                try:
                    mp3_bytes = await tts_task
                finally:
                    clause_queue.task_done()

                mp3_parts.append(mp3_bytes)
                if first_clause:
                    first_clause = False
                    first_tts_ms = int((time.perf_counter() - t_tts_start) * 1000)
                    first_audio_ms = int((time.perf_counter() - t_llm_start) * 1000)
                    record["metrics"] = {
                        "asr_ms": asr_ms,
                        "llm_ms": clause_llm_ms,
                        "tts_ms": first_tts_ms,
                        "total_ms": asr_ms + first_audio_ms,
                    }
                    if record["status"] not in ("playing", "done", "error"):
                        record["status"] = "queued"
                    await self.broadcast({"type": "utterance_updated", "utterance": record})

                enqueued_count += 1
                if remote_client_id and self.remote_send:
                    if record["status"] != "playing":
                        record["status"] = "playing"
                        await self.broadcast({"type": "utterance_updated", "utterance": record})
                    await self._send_remote_audio_file(remote_client_id, record["id"], mp3_bytes)
                    played_count += 1
                else:
                    await self.playback.enqueue(
                        mp3_bytes=mp3_bytes,
                        output_device_id=self.config.output_device_id,
                        on_start=_on_clause_start,
                        on_done=_on_clause_done,
                        on_error=_on_clause_error,
                    )

            all_clauses_enqueued = True
            if mp3_parts:
                self._store_audio_cache(record["id"], _concat_audio_parts(mp3_parts))
                record["audio_ready"] = True
                if llm_done_ms > 0:
                    record["metrics"]["llm_ms"] = llm_done_ms
                if played_count >= enqueued_count and record["status"] not in ("done", "error"):
                    record["status"] = "done"
                await self.broadcast({"type": "utterance_updated", "utterance": record})

        consumer_task = asyncio.create_task(_consume_clauses())

        try:
            messages: List[dict] = [
                {
                    "role": "system",
                    "content": self._build_system_prompt(target_lang, llm_tone_hint=llm_tone_hint),
                }
            ]
            for prev_zh, prev_fg in self._context_history[-5:]:
                messages.append({"role": "user", "content": prev_zh})
                messages.append({"role": "assistant", "content": prev_fg})
            messages.append({"role": "user", "content": chinese_text})

            temp = (
                0.35
                if self.config.translation_mode == "native"
                else (0.15 if self.config.translation_mode == "faithful" else 0.45)
            )
            stream = await self._create_llm_stream(messages, temperature=temp, max_tokens=100)

            full_chunks: List[str] = []
            clause_buf = ""
            clauses_dispatched = 0

            async for event in stream:
                delta = event.choices[0].delta.content if event.choices else None
                if not delta:
                    continue
                full_chunks.append(delta)
                clause_buf += delta
                record["translated_text"] = "".join(full_chunks)
                await self.broadcast(
                    {
                        "type": "utterance_delta",
                        "id": record["id"],
                        "translated_text": record["translated_text"],
                    }
                )

                while True:
                    ready_clause, remainder = _extract_ready_clause(
                        clause_buf, is_first_clause=(clauses_dispatched == 0)
                    )
                    if not ready_clause:
                        break
                    clause_buf = remainder
                    cleaned_clause = _clean_translation_output(ready_clause)
                    if cleaned_clause and _has_speakable_content(cleaned_clause):
                        clauses_dispatched += 1
                        clause_llm_ms = int((time.perf_counter() - t_llm_start) * 1000)
                        t_tts = time.perf_counter()
                        tts_task = asyncio.create_task(
                            self._synthesize_tts(
                                cleaned_clause,
                                target_lang,
                                voice,
                                tts_rate,
                                emotion_code=emotion_code,
                            )
                        )
                        pending_tts_tasks.append(tts_task)
                        await clause_queue.put((tts_task, t_tts, clause_llm_ms))

            llm_done_ms = int((time.perf_counter() - t_llm_start) * 1000)
            translated = _clean_translation_output("".join(full_chunks))
            if not translated:
                raise RuntimeError("DeepSeek 返回空译文。")
            record["translated_text"] = translated
            self._remember_output(translated)
            self._context_history.append((chinese_text, translated))
            if len(self._context_history) > 5:
                self._context_history.pop(0)

            tail_clause = _clean_translation_output(clause_buf)
            if tail_clause and _has_speakable_content(tail_clause):
                clauses_dispatched += 1
                t_tts = time.perf_counter()
                tts_task = asyncio.create_task(
                    self._synthesize_tts(
                        tail_clause,
                        target_lang,
                        voice,
                        tts_rate,
                        emotion_code=emotion_code,
                    )
                )
                pending_tts_tasks.append(tts_task)
                await clause_queue.put((tts_task, t_tts, llm_done_ms))

            if clauses_dispatched == 0:
                raise RuntimeError("DeepSeek 未返回可播报外语文本。")

            if record["status"] == "translating":
                record["status"] = "synthesizing"
                await self.broadcast({"type": "utterance_updated", "utterance": record})

            await clause_queue.put(None)
            await consumer_task
        except Exception as exc:
            for t in pending_tts_tasks:
                if not t.done():
                    t.cancel()
            if not consumer_task.done():
                consumer_task.cancel()
                try:
                    await consumer_task
                except asyncio.CancelledError:
                    pass
                except Exception:
                    pass
            record["status"] = "error"
            record["error"] = str(exc)
            await self.broadcast({"type": "utterance_updated", "utterance": record})
            await self.broadcast({"type": "error", "message": f"同传处理失败: {exc}"})
            return

    async def process_audio_segment(
        self, wav_bytes: bytes, remote_client_id: Optional[str] = None
    ) -> None:
        record = self._make_record(source="mic", status="recognizing")
        self._append_utterance(record)
        await self.broadcast({"type": "utterance_created", "utterance": record})

        t_asr_start = time.perf_counter()
        llm_tone_hint: Optional[str] = None
        emotion_code: Optional[str] = None
        emotion_payload: Optional[dict] = None
        try:
            asr_cfg = get_asr_settings()
            if asr_cfg["provider"] == "local":
                asr_res = await asyncio.to_thread(
                    self.local_asr.transcribe_wav_with_emotion, wav_bytes
                )
                transcript = (asr_res.get("text") or "").strip()
                llm_tone_hint = asr_res.get("llm_tone_hint")
                emotion_code = asr_res.get("emotion") or "neutral"
                emotion_payload = {
                    "code": emotion_code,
                    "label": asr_res.get("emotion_label") or "🙂 自然口语",
                }
            else:
                client, model = self._get_groq_client()
                audio_file = io.BytesIO(wav_bytes)
                audio_file.name = "speech.wav"
                resp = await client.audio.transcriptions.create(
                    model=model,
                    file=audio_file,
                    language="zh",
                    temperature=0.0,
                    response_format="json",
                )
                transcript = (getattr(resp, "text", "") or "").strip()
        except Exception as exc:
            record["status"] = "error"
            record["error"] = str(exc)
            await self.broadcast({"type": "utterance_updated", "utterance": record})
            await self.broadcast({"type": "error", "message": f"ASR 识别失败: {exc}"})
            return

        asr_ms = int((time.perf_counter() - t_asr_start) * 1000)
        if not _is_valid_transcript(transcript) or self._is_recent_echo(transcript):
            if record in self.utterances:
                self.utterances.remove(record)
            await self.broadcast({"type": "utterance_discarded", "id": record["id"]})
            return

        record["original_text"] = transcript
        record["emotion"] = emotion_payload
        record["metrics"]["asr_ms"] = asr_ms
        record["metrics"]["total_ms"] = asr_ms
        await self._translate_and_speak(
            record,
            asr_ms=asr_ms,
            llm_tone_hint=llm_tone_hint,
            emotion_code=emotion_code,
            remote_client_id=remote_client_id,
        )

    async def process_manual_text(
        self, chinese_text: str, remote_client_id: Optional[str] = None
    ) -> dict:
        record = self._make_record(
            source="manual",
            status="translating",
            original_text=chinese_text.strip(),
        )
        self._append_utterance(record)
        await self.broadcast({"type": "utterance_created", "utterance": record})
        await self._translate_and_speak(record, asr_ms=0, remote_client_id=remote_client_id)
        return record

    async def trigger_hotkey(
        self,
        hotkey_id: str,
        custom_text: Optional[str] = None,
        remote_client_id: Optional[str] = None,
    ) -> dict:
        hotkey = next((h for h in self.hotkeys if h.id == hotkey_id), None)
        if hotkey is None:
            raise ValueError(f"未知快捷话术 ID: {hotkey_id}")

        target_lang = self.config.target_lang
        voice = self.config.voice
        tts_rate = self.config.tts_rate

        spoken_text = (custom_text or "").strip() or hotkey.scripts.get(target_lang) or hotkey.scripts.get("en", "")
        if not spoken_text:
            raise RuntimeError(f"快捷话术 {hotkey.key} 在语种 {target_lang} 下暂无脚本。")

        record = self._make_record(
            source="hotkey",
            status="synthesizing",
            original_text=f"[{hotkey.key}] {hotkey.label}",
            translated_text=spoken_text,
            hotkey_key=hotkey.key,
        )
        self._append_utterance(record)
        await self.broadcast({"type": "utterance_created", "utterance": record})

        cache_key = (spoken_text, self.config.tts_engine, voice, tts_rate)
        t_tts_start = time.perf_counter()
        try:
            mp3_bytes = self.hotkey_audio_cache.get(cache_key)
            if mp3_bytes is None:
                mp3_bytes = await self._synthesize_tts(spoken_text, target_lang, voice, tts_rate)
                self.hotkey_audio_cache[cache_key] = mp3_bytes
        except Exception as exc:
            record["status"] = "error"
            record["error"] = str(exc)
            await self.broadcast({"type": "utterance_updated", "utterance": record})
            await self.broadcast({"type": "error", "message": f"快捷话术语音合成失败: {exc}"})
            return record

        tts_ms = int((time.perf_counter() - t_tts_start) * 1000)
        record["metrics"] = {"asr_ms": 0, "llm_ms": 0, "tts_ms": tts_ms, "total_ms": tts_ms}
        record["audio_ready"] = True
        self._store_audio_cache(record["id"], mp3_bytes)
        record["status"] = "queued"
        await self.broadcast({"type": "utterance_updated", "utterance": record})

        await self._enqueue_playback(record, mp3_bytes, remote_client_id=remote_client_id)
        self._remember_output(record["translated_text"])
        return record

    async def replay_utterance(
        self, utterance_id: str, remote_client_id: Optional[str] = None
    ) -> dict:
        record = next((u for u in self.utterances if u["id"] == utterance_id), None)
        if record is None:
            raise ValueError("未找到对应的字幕记录。")
        if not record.get("translated_text"):
            raise RuntimeError("该条记录尚无外语译文，无法重播。")

        mp3_bytes = self.audio_cache.get(utterance_id)
        if mp3_bytes is None:
            mp3_bytes = await self._synthesize_tts(
                record["translated_text"],
                record.get("target_lang") or self.config.target_lang,
                self.config.voice,
                self.config.tts_rate,
            )
            self._store_audio_cache(utterance_id, mp3_bytes)
            record["audio_ready"] = True

        await self._enqueue_playback(record, mp3_bytes, remote_client_id=remote_client_id)
        self._remember_output(record["translated_text"])
        return record

    async def clear_utterances(self) -> None:
        self.utterances.clear()
        self.audio_cache.clear()
        self.clear_context()
        await self.broadcast({"type": "utterances_cleared"})
