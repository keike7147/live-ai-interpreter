from __future__ import annotations

import asyncio
import base64
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Dict, List, Optional, Set

from fastapi import FastAPI, File, Form, Header, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .audio_devices import (
    PlaybackWorker,
    is_output_device_virtual,
    list_audio_devices,
    play_test_tone_sync,
    refresh_audio_devices,
)
from .config import (
    COSYVOICE_PRESET_VOICES,
    LANGUAGES,
    PROJECT_ROOT,
    ProductKnowledge,
    RuntimeConfig,
    VOICES_BY_LANG,
    create_default_hotkeys,
    get_api_status,
)
from .cosyvoice_tts import CosyVoiceManager, SAMPLES_DIR
from .pipeline import InterpretationPipeline
from .vad_capture import VADCapture


class ConfigPatch(BaseModel):
    target_lang: Optional[str] = None
    translation_mode: Optional[str] = None
    voice: Optional[str] = None
    tts_engine: Optional[str] = None
    tts_rate: Optional[str] = None
    cloned_voice_id: Optional[str] = None
    input_device_id: Optional[int] = None
    output_device_id: Optional[int] = None
    vad_energy_threshold: Optional[float] = Field(default=None, ge=0.001, le=0.2)
    vad_silence_duration: Optional[float] = Field(default=None, ge=0.12, le=2.0)
    vad_min_speech_duration: Optional[float] = Field(default=None, ge=0.1, le=2.0)
    vad_max_speech_duration: Optional[float] = Field(default=None, ge=2.0, le=20.0)
    echo_guard: Optional[bool] = None


class ProductKBPayload(BaseModel):
    product_name: str = ""
    price_promo: str = ""
    selling_points: str = ""
    extra_notes: str = ""


class HotkeyTriggerPayload(BaseModel):
    custom_text: Optional[str] = None


class HotkeyUpdatePayload(BaseModel):
    label: Optional[str] = None
    lang: Optional[str] = None
    text: Optional[str] = None


class ManualTranslatePayload(BaseModel):
    text: str


class AudioTestPayload(BaseModel):
    output_device_id: Optional[int] = None


class BindVoicePayload(BaseModel):
    name: str
    voice_id: str
    target_model: Optional[str] = None


class TestVoicePayload(BaseModel):
    voice_id: str
    text: Optional[str] = None
    target_lang: Optional[str] = None
    model: Optional[str] = None


class ConnectionManager:
    def __init__(self) -> None:
        self._clients: Set[WebSocket] = set()
        self._clients_by_id: Dict[str, WebSocket] = {}

    async def connect(self, ws: WebSocket, client_id: Optional[str] = None) -> None:
        await ws.accept()
        self._clients.add(ws)
        if client_id:
            self._clients_by_id[client_id] = ws

    def disconnect(self, ws: WebSocket, client_id: Optional[str] = None) -> None:
        self._clients.discard(ws)
        if client_id and self._clients_by_id.get(client_id) is ws:
            self._clients_by_id.pop(client_id, None)

    async def send_to_client(self, client_id: str, message: dict) -> bool:
        ws = self._clients_by_id.get(client_id)
        if ws is None:
            return False
        try:
            await ws.send_json(message)
            return True
        except Exception:
            self._clients.discard(ws)
            self._clients_by_id.pop(client_id, None)
            return False

    async def broadcast(self, message: dict) -> None:
        if not self._clients:
            return
        dead: List[WebSocket] = []
        for ws in list(self._clients):
            try:
                await ws.send_json(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._clients.discard(ws)


class StudioState:
    def __init__(self) -> None:
        self.config = RuntimeConfig()
        self.product_kb = ProductKnowledge()
        self.hotkeys = create_default_hotkeys()
        self.devices: Dict[str, object] = list_audio_devices()
        self.config.input_device_id = self.devices.get("default_input_id")
        self.config.output_device_id = self.devices.get("default_output_id")

        self.ws_manager = ConnectionManager()
        self.playback = PlaybackWorker()
        self.cosyvoice = CosyVoiceManager()
        self.pipeline = InterpretationPipeline(
            config=self.config,
            product_kb=self.product_kb,
            hotkeys=self.hotkeys,
            playback=self.playback,
            broadcast=self.ws_manager.broadcast,
            cosyvoice=self.cosyvoice,
            remote_send=self.ws_manager.send_to_client,
        )
        self.segment_queue: asyncio.Queue = asyncio.Queue()
        self.vad_capture: Optional[VADCapture] = None
        self.consumer_task: Optional[asyncio.Task] = None
        self.running = False

    def snapshot(self) -> dict:
        return {
            "running": self.running,
            "config": self.config.to_dict(),
            "api_status": get_api_status(),
            "devices": self.devices,
            "languages": LANGUAGES,
            "voices_by_lang": VOICES_BY_LANG,
            "cosyvoice_presets": COSYVOICE_PRESET_VOICES,
            "cloned_voices": self.cosyvoice.list_cloned_voices(),
            "product_kb": self.product_kb.to_dict(),
            "hotkeys": [h.to_dict() for h in self.hotkeys],
            "utterances": self.pipeline.utterances,
        }


state = StudioState()


async def _consume_vad_segments() -> None:
    while True:
        wav_bytes = await state.segment_queue.get()
        try:
            if state.running:
                await state.pipeline.process_audio_segment(wav_bytes)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            await state.ws_manager.broadcast({"type": "error", "message": f"同传流水线异常: {exc}"})
        finally:
            state.segment_queue.task_done()


@asynccontextmanager
async def lifespan(app: FastAPI):
    loop = asyncio.get_running_loop()

    def _on_level(payload: dict) -> None:
        asyncio.create_task(state.ws_manager.broadcast({"type": "audio_level", **payload}))

    def _on_vad_error(msg: str) -> None:
        asyncio.create_task(state.ws_manager.broadcast({"type": "error", "message": msg}))

    def _should_suppress_vad() -> bool:
        return bool(
            state.config.echo_guard
            and state.playback.is_echo_window(0.18)
        )

    state.vad_capture = VADCapture(
        config=state.config,
        loop=loop,
        segment_queue=state.segment_queue,
        on_level=_on_level,
        on_error=_on_vad_error,
        should_suppress=_should_suppress_vad,
    )
    state.playback.start()
    state.consumer_task = asyncio.create_task(_consume_vad_segments(), name="vad-consumer")
    asyncio.create_task(asyncio.to_thread(state.pipeline.warmup_local_models), name="local-models-warmup")
    asyncio.create_task(state.pipeline.warmup_llm(), name="llm-warmup")
    try:
        yield
    finally:
        state.running = False
        if state.vad_capture:
            state.vad_capture.stop()
        if state.consumer_task:
            state.consumer_task.cancel()
            try:
                await state.consumer_task
            except asyncio.CancelledError:
                pass
        await state.playback.stop()
        await state.pipeline.close()


app = FastAPI(
    title="跨境直播 AI 实时同传中控工作台 API",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
async def health():
    return {
        "status": "ok",
        "running": state.running,
        "api_status": get_api_status(),
    }


@app.get("/api/state")
async def get_state():
    return state.snapshot()


@app.get("/api/devices")
async def get_devices():
    state.devices = list_audio_devices()
    return state.devices


@app.post("/api/devices/refresh")
async def post_refresh_devices():
    state.devices = refresh_audio_devices(is_capturing=state.running)
    in_ids = {d["id"] for d in state.devices.get("inputs", [])}
    out_ids = {d["id"] for d in state.devices.get("outputs", [])}
    if state.config.input_device_id not in in_ids:
        state.config.input_device_id = state.devices.get("default_input_id")
    if state.config.output_device_id not in out_ids:
        state.config.output_device_id = state.devices.get("default_output_id")
    await state.ws_manager.broadcast({"type": "devices_updated", "devices": state.devices})
    await state.ws_manager.broadcast({"type": "config_updated", "config": state.config.to_dict()})
    return state.devices


@app.post("/api/config")
async def update_config(patch: ConfigPatch):
    prev_input_id = state.config.input_device_id

    if patch.target_lang is not None:
        if patch.target_lang not in VOICES_BY_LANG:
            raise HTTPException(status_code=400, detail=f"不支持的目标语种: {patch.target_lang}")
        if patch.target_lang != state.config.target_lang:
            state.pipeline.clear_context()
        state.config.target_lang = patch.target_lang
        effective_engine = patch.tts_engine or state.config.tts_engine
        if effective_engine != "cosyvoice":
            valid_voice_ids = {v["id"] for v in VOICES_BY_LANG[patch.target_lang]}
            if patch.voice is None and state.config.voice not in valid_voice_ids:
                state.config.voice = VOICES_BY_LANG[patch.target_lang][0]["id"]

    if patch.translation_mode is not None:
        if patch.translation_mode not in ("native", "faithful", "ecommerce"):
            raise HTTPException(status_code=400, detail=f"不支持的翻译模式: {patch.translation_mode}")
        state.config.translation_mode = patch.translation_mode
    if patch.cloned_voice_id is not None:
        state.config.cloned_voice_id = patch.cloned_voice_id.strip() or None
    if patch.voice is not None:
        state.config.voice = patch.voice
    if patch.tts_engine is not None:
        if patch.tts_engine not in ("local", "cosyvoice", "edge"):
            raise HTTPException(status_code=400, detail=f"不支持的 TTS 引擎: {patch.tts_engine}")
        state.config.tts_engine = patch.tts_engine
        if patch.tts_engine == "cosyvoice":
            if patch.voice is None and state.config.voice.endswith("Neural"):
                cloned = state.cosyvoice.list_cloned_voices()
                state.config.voice = (
                    state.config.cloned_voice_id
                    or (cloned[0]["voice_id"] if cloned else COSYVOICE_PRESET_VOICES[0]["id"])
                )
        else:
            valid_voice_ids = {v["id"] for v in VOICES_BY_LANG.get(state.config.target_lang, [])}
            if patch.voice is None and valid_voice_ids and state.config.voice not in valid_voice_ids:
                state.config.voice = VOICES_BY_LANG[state.config.target_lang][0]["id"]
    if patch.tts_rate is not None:
        state.config.tts_rate = patch.tts_rate
    if patch.input_device_id is not None:
        state.config.input_device_id = patch.input_device_id
    if patch.output_device_id is not None:
        state.config.output_device_id = patch.output_device_id
    if patch.vad_energy_threshold is not None:
        state.config.vad_energy_threshold = patch.vad_energy_threshold
    if patch.vad_silence_duration is not None:
        state.config.vad_silence_duration = patch.vad_silence_duration
    if patch.vad_min_speech_duration is not None:
        state.config.vad_min_speech_duration = patch.vad_min_speech_duration
    if patch.vad_max_speech_duration is not None:
        state.config.vad_max_speech_duration = patch.vad_max_speech_duration
    if patch.echo_guard is not None:
        state.config.echo_guard = patch.echo_guard

    if (
        state.running
        and state.vad_capture is not None
        and patch.input_device_id is not None
        and patch.input_device_id != prev_input_id
    ):
        try:
            state.vad_capture.start(state.config.input_device_id)
        except Exception as exc:
            state.running = False
            await state.ws_manager.broadcast({"type": "status_changed", "running": False})
            raise HTTPException(status_code=500, detail=str(exc))

    cfg_dict = state.config.to_dict()
    await state.ws_manager.broadcast({"type": "config_updated", "config": cfg_dict})
    return cfg_dict


@app.post("/api/session/start")
async def start_session():
    if state.running:
        return {"running": True, "api_status": get_api_status()}
    if state.vad_capture is None:
        raise HTTPException(status_code=500, detail="音频采集引擎尚未初始化。")

    try:
        state.vad_capture.start(state.config.input_device_id)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))

    state.running = True
    await state.ws_manager.broadcast({"type": "status_changed", "running": True})
    api_status = get_api_status()
    if not api_status["ready"]:
        missing = "、".join(api_status["missing_keys"])
        await state.ws_manager.broadcast(
            {
                "type": "error",
                "message": f"麦克风监听已开启，但检测到 {missing} 尚未配置，语音识别/翻译将在填入 .env Key 后生效。",
            }
        )
    return {"running": True, "api_status": api_status}


@app.post("/api/session/stop")
async def stop_session():
    state.running = False
    if state.vad_capture:
        state.vad_capture.stop()
    while not state.segment_queue.empty():
        try:
            state.segment_queue.get_nowait()
            state.segment_queue.task_done()
        except asyncio.QueueEmpty:
            break
    state.playback.clear_pending()
    await state.ws_manager.broadcast({"type": "status_changed", "running": False})
    return {"running": False}


@app.post("/api/product-kb")
async def update_product_kb(payload: ProductKBPayload):
    state.product_kb.product_name = payload.product_name.strip()
    state.product_kb.price_promo = payload.price_promo.strip()
    state.product_kb.selling_points = payload.selling_points.strip()
    state.product_kb.extra_notes = payload.extra_notes.strip()
    kb_dict = state.product_kb.to_dict()
    await state.ws_manager.broadcast({"type": "product_kb_updated", "product_kb": kb_dict})
    return kb_dict


@app.post("/api/hotkeys/{hotkey_id}/trigger")
async def trigger_hotkey(
    hotkey_id: str,
    payload: Optional[HotkeyTriggerPayload] = None,
    x_remote_client_id: Optional[str] = Header(default=None, alias="X-Remote-Client-Id"),
):
    custom_text = payload.custom_text if payload else None
    try:
        record = await state.pipeline.trigger_hotkey(
            hotkey_id, custom_text=custom_text, remote_client_id=x_remote_client_id
        )
        return record
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.put("/api/hotkeys/{hotkey_id}")
async def update_hotkey(hotkey_id: str, payload: HotkeyUpdatePayload):
    hotkey = next((h for h in state.hotkeys if h.id == hotkey_id), None)
    if hotkey is None:
        raise HTTPException(status_code=404, detail=f"未找到快捷话术: {hotkey_id}")
    if payload.label is not None and payload.label.strip():
        hotkey.label = payload.label.strip()
    if payload.text is not None:
        lang = payload.lang or state.config.target_lang
        hotkey.scripts[lang] = payload.text.strip()
    hotkeys_list = [h.to_dict() for h in state.hotkeys]
    await state.ws_manager.broadcast({"type": "hotkeys_updated", "hotkeys": hotkeys_list})
    return hotkey.to_dict()


@app.post("/api/utterances/{utterance_id}/replay")
async def replay_utterance(
    utterance_id: str,
    x_remote_client_id: Optional[str] = Header(default=None, alias="X-Remote-Client-Id"),
):
    try:
        return await state.pipeline.replay_utterance(
            utterance_id, remote_client_id=x_remote_client_id
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/utterances/clear")
async def clear_utterances():
    await state.pipeline.clear_utterances()
    return {"cleared": True}


@app.post("/api/remote/segment")
async def upload_remote_segment(
    request: Request,
    x_remote_client_id: Optional[str] = Header(default=None, alias="X-Remote-Client-Id"),
    client_id: Optional[str] = None,
):
    wav_bytes = await request.body()
    if not wav_bytes or len(wav_bytes) < 64:
        raise HTTPException(status_code=400, detail="音频片段为空。")
    cid = (x_remote_client_id or client_id or "").strip() or None
    asyncio.create_task(state.pipeline.process_audio_segment(wav_bytes, remote_client_id=cid))
    return {"accepted": True}


@app.post("/api/test/translate")
async def test_translate(
    payload: ManualTranslatePayload,
    x_remote_client_id: Optional[str] = Header(default=None, alias="X-Remote-Client-Id"),
):
    text = payload.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="请输入待翻译测试的中文话术。")
    return await state.pipeline.process_manual_text(text, remote_client_id=x_remote_client_id)


@app.post("/api/test/audio-output")
async def test_audio_output(payload: Optional[AudioTestPayload] = None):
    dev_id = payload.output_device_id if payload and payload.output_device_id is not None else state.config.output_device_id
    try:
        result = await asyncio.to_thread(play_test_tone_sync, dev_id)
        return {"ok": True, **result}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"音频测试播放失败: {exc}")


@app.get("/api/voices/cloned")
async def list_cloned_voices():
    return {
        "cloned_voices": state.cosyvoice.list_cloned_voices(),
        "presets": COSYVOICE_PRESET_VOICES,
    }


@app.post("/api/voices/sync")
async def sync_cloned_voices():
    try:
        voices = await asyncio.to_thread(state.cosyvoice.sync_remote_voices)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"同步百炼云端音色失败: {exc}")
    await state.ws_manager.broadcast({"type": "cloned_voices_updated", "cloned_voices": voices})
    return {"cloned_voices": voices}


@app.post("/api/voices/clone")
async def clone_voice(
    name: str = Form(...),
    audio_url: str = Form(""),
    target_model: str = Form(""),
    file: Optional[UploadFile] = File(default=None),
):
    file_bytes: Optional[bytes] = None
    filename: Optional[str] = None
    if file is not None:
        file_bytes = await file.read()
        filename = file.filename
    try:
        record = await asyncio.to_thread(
            state.cosyvoice.clone_voice,
            name,
            audio_url.strip() or None,
            file_bytes,
            filename,
            target_model.strip() or None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"百炼声音克隆失败: {exc}")

    voices = state.cosyvoice.list_cloned_voices()
    await state.ws_manager.broadcast({"type": "cloned_voices_updated", "cloned_voices": voices})
    return {"voice": record, "cloned_voices": voices}


@app.post("/api/voices/bind")
async def bind_cloned_voice(payload: BindVoicePayload):
    try:
        record = state.cosyvoice.bind_voice(
            name=payload.name,
            voice_id=payload.voice_id,
            target_model=payload.target_model,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    voices = state.cosyvoice.list_cloned_voices()
    await state.ws_manager.broadcast({"type": "cloned_voices_updated", "cloned_voices": voices})
    return {"voice": record, "cloned_voices": voices}


@app.delete("/api/voices/{item_id}")
async def delete_cloned_voice(item_id: str):
    removed = await asyncio.to_thread(state.cosyvoice.delete_voice, item_id)
    if removed is None:
        raise HTTPException(status_code=404, detail="未找到对应的克隆音色记录。")

    if state.config.cloned_voice_id == removed.get("voice_id"):
        state.config.cloned_voice_id = None
    if state.config.voice == removed.get("voice_id"):
        remaining = state.cosyvoice.list_cloned_voices()
        if state.config.tts_engine == "cosyvoice":
            state.config.voice = (
                remaining[0]["voice_id"] if remaining else COSYVOICE_PRESET_VOICES[0]["id"]
            )
    voices = state.cosyvoice.list_cloned_voices()
    await state.ws_manager.broadcast({"type": "cloned_voices_updated", "cloned_voices": voices})
    await state.ws_manager.broadcast({"type": "config_updated", "config": state.config.to_dict()})
    return {"deleted": True, "cloned_voices": voices}


@app.post("/api/voices/test")
async def test_cloned_voice(
    payload: TestVoicePayload,
    x_remote_client_id: Optional[str] = Header(default=None, alias="X-Remote-Client-Id"),
):
    sample_text = (payload.text or "").strip() or (
        "Hey everyone, welcome to my live stream! Sounds just like me, right?"
    )
    target_lang = (payload.target_lang or state.config.target_lang or "en").strip()
    try:
        wav_bytes = await asyncio.to_thread(
            state.cosyvoice.synthesize_wav_bytes,
            sample_text,
            payload.voice_id,
            state.config.tts_rate,
            None,
            target_lang,
            payload.model,
        )
        if x_remote_client_id:
            await state.ws_manager.send_to_client(
                x_remote_client_id,
                {
                    "type": "remote_audio_file",
                    "utterance_id": "voice-test",
                    "mime": "audio/wav",
                    "audio_b64": base64.b64encode(wav_bytes).decode("ascii"),
                },
            )
        else:
            await state.playback.enqueue(
                mp3_bytes=wav_bytes,
                output_device_id=state.config.output_device_id,
            )
        return {"ok": True, "voice_id": payload.voice_id, "text": sample_text}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/voices/samples/{filename}")
async def get_voice_sample(filename: str):
    safe_name = Path(filename).name
    sample_path = SAMPLES_DIR / safe_name
    if not sample_path.is_file():
        raise HTTPException(status_code=404, detail="样本音频不存在。")
    return FileResponse(sample_path, media_type="audio/wav", filename=safe_name)


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    client_id = (ws.query_params.get("client_id") or "").strip() or None
    await state.ws_manager.connect(ws, client_id=client_id)
    try:
        await ws.send_json({"type": "init_state", **state.snapshot()})
        while True:
            msg = await ws.receive_text()
            if msg == "ping":
                await ws.send_text("pong")
    except WebSocketDisconnect:
        state.ws_manager.disconnect(ws, client_id=client_id)
    except Exception:
        state.ws_manager.disconnect(ws, client_id=client_id)


FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"
if (FRONTEND_DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST / "assets")), name="frontend-assets")


@app.get("/")
async def serve_spa_index():
    index_file = FRONTEND_DIST / "index.html"
    if index_file.is_file():
        return FileResponse(index_file)
    return {"message": "Frontend not built yet. Run `npm run build` in frontend/."}
