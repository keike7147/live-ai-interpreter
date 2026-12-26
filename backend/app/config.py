from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ENV_PATH = PROJECT_ROOT / ".env"
load_dotenv(dotenv_path=ENV_PATH, override=False)

LANGUAGES: List[Dict[str, str]] = [
    {"code": "en", "name": "English", "native": "English", "flag": "🇺🇸"},
    {"code": "es", "name": "Spanish", "native": "Español", "flag": "🇪🇸"},
    {"code": "th", "name": "Thai", "native": "ไทย", "flag": "🇹🇭"},
    {"code": "vi", "name": "Vietnamese", "native": "Tiếng Việt", "flag": "🇻🇳"},
    {"code": "id", "name": "Indonesian", "native": "Bahasa Indonesia", "flag": "🇮🇩"},
    {"code": "ja", "name": "Japanese", "native": "日本語", "flag": "🇯🇵"},
]

LANGUAGE_NAMES: Dict[str, str] = {item["code"]: item["name"] for item in LANGUAGES}

VOICES_BY_LANG: Dict[str, List[Dict[str, str]]] = {
    "en": [
        {"id": "en-US-JennyNeural", "name": "Heart / Jenny (美式自然女声)", "gender": "female", "style": "自然拟人"},
        {"id": "en-US-AriaNeural", "name": "Bella / Aria (美式活力女声)", "gender": "female", "style": "明快表现力"},
        {"id": "en-US-GuyNeural", "name": "Michael / Guy (美式磁性男声)", "gender": "male", "style": "自然磁性"},
        {"id": "en-GB-SoniaNeural", "name": "Emma / Sonia (英式优雅女声)", "gender": "female", "style": "自然英音"},
    ],
    "es": [
        {"id": "es-MX-DaliaNeural", "name": "Dalia / Dora (自然西语女声)", "gender": "female", "style": "自然亲切"},
        {"id": "es-MX-JorgeNeural", "name": "Jorge / Alex (自然西语男声)", "gender": "male", "style": "饱满自然"},
        {"id": "es-ES-ElviraNeural", "name": "Elvira (西语女声 · 清晰悦耳)", "gender": "female", "style": "清晰流畅"},
    ],
    "th": [
        {"id": "th-TH-PremwadeeNeural", "name": "Premwadee (泰语女声 · 甜美带货)", "gender": "female", "style": "甜美亲和"},
        {"id": "th-TH-NiwatNeural", "name": "Niwat (泰语男声 · 稳重清晰)", "gender": "male", "style": "稳重清晰"},
    ],
    "vi": [
        {"id": "vi-VN-HoaiMyNeural", "name": "HoaiMy (越南女声 · 轻快流畅)", "gender": "female", "style": "轻快热情"},
        {"id": "vi-VN-NamMinhNeural", "name": "NamMinh (越南男声 · 真诚有力)", "gender": "male", "style": "真诚直接"},
    ],
    "id": [
        {"id": "id-ID-GadisNeural", "name": "Gadis (印尼女声 · 活泼亲切)", "gender": "female", "style": "活泼带货"},
        {"id": "id-ID-ArdiNeural", "name": "Ardi (印尼男声 · 热情稳健)", "gender": "male", "style": "稳健热情"},
    ],
    "ja": [
        {"id": "ja-JP-NanamiNeural", "name": "Nanami (日语女声 · 礼貌种草)", "gender": "female", "style": "亲切礼貌"},
        {"id": "ja-JP-KeitaNeural", "name": "Keita (日语男声 · 清爽解说)", "gender": "male", "style": "清爽自然"},
    ],
}

COSYVOICE_PRESET_VOICES: List[Dict[str, str]] = [
    {"id": "longanhuan", "name": "龙安欢 (CosyVoice3 极速活力女声)", "gender": "female", "style": "极速活力", "model": "cosyvoice-v3-flash"},
    {"id": "longxiaochun_v3", "name": "龙小淳v3 (CosyVoice3 极速自然女声)", "gender": "female", "style": "亲切自然", "model": "cosyvoice-v3-flash"},
    {"id": "longanyang", "name": "龙安洋 (CosyVoice3 极速磁性男声)", "gender": "male", "style": "极速磁性", "model": "cosyvoice-v3-flash"},
    {"id": "loongbella_v2", "name": "龙贝拉 (CosyVoice2 活力女声)", "gender": "female", "style": "明快表现力", "model": "cosyvoice-v2"},
    {"id": "longxiaochun_v2", "name": "龙小淳v2 (CosyVoice2 自然女声)", "gender": "female", "style": "自然流畅", "model": "cosyvoice-v2"},
    {"id": "longshu_v2", "name": "龙书 (CosyVoice2 磁性男声)", "gender": "male", "style": "稳重磁性", "model": "cosyvoice-v2"},
]


@dataclass
class RuntimeConfig:
    target_lang: str = os.getenv("DEFAULT_TARGET_LANG", "en")
    translation_mode: str = os.getenv("DEFAULT_TRANSLATION_MODE", "native")
    voice: str = os.getenv("DEFAULT_VOICE", "en-US-JennyNeural")
    tts_engine: str = os.getenv("DEFAULT_TTS_ENGINE", "local")
    tts_rate: str = os.getenv("DEFAULT_TTS_RATE", "+5%")
    cloned_voice_id: Optional[str] = None
    input_device_id: Optional[int] = None
    output_device_id: Optional[int] = None
    vad_energy_threshold: float = float(os.getenv("VAD_ENERGY_THRESHOLD", "0.015"))
    vad_silence_duration: float = float(os.getenv("VAD_SILENCE_DURATION", "0.18"))
    vad_min_speech_duration: float = float(os.getenv("VAD_MIN_SPEECH_DURATION", "0.35"))
    vad_max_speech_duration: float = float(os.getenv("VAD_MAX_SPEECH_DURATION", "8.0"))
    audio_sample_rate: int = int(os.getenv("AUDIO_SAMPLE_RATE", "16000"))
    echo_guard: bool = True

    def to_dict(self) -> dict:
        return {
            "target_lang": self.target_lang,
            "translation_mode": self.translation_mode,
            "voice": self.voice,
            "tts_engine": self.tts_engine,
            "tts_rate": self.tts_rate,
            "cloned_voice_id": self.cloned_voice_id,
            "input_device_id": self.input_device_id,
            "output_device_id": self.output_device_id,
            "vad_energy_threshold": self.vad_energy_threshold,
            "vad_silence_duration": self.vad_silence_duration,
            "vad_min_speech_duration": self.vad_min_speech_duration,
            "vad_max_speech_duration": self.vad_max_speech_duration,
            "audio_sample_rate": self.audio_sample_rate,
            "echo_guard": self.echo_guard,
        }


@dataclass
class ProductKnowledge:
    product_name: str = ""
    price_promo: str = ""
    selling_points: str = ""
    extra_notes: str = ""

    def to_dict(self) -> dict:
        return {
            "product_name": self.product_name,
            "price_promo": self.price_promo,
            "selling_points": self.selling_points,
            "extra_notes": self.extra_notes,
        }


@dataclass
class HotkeyItem:
    id: str
    key: str
    label: str
    description: str
    scripts: Dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "key": self.key,
            "label": self.label,
            "description": self.description,
            "scripts": dict(self.scripts),
        }


def create_default_hotkeys() -> List[HotkeyItem]:
    return [
        HotkeyItem(
            id="welcome",
            key="F1",
            label="欢迎进直播间",
            description="新观众进场破冰与停留引导",
            scripts={
                "en": "Hey everyone, welcome to the live stream! So glad you're here—drop a hi in the chat and check out today's flash deal!",
                "es": "¡Hola a todos, bienvenidos al directo! Qué alegría tenerlos aquí, saluden en el chat y miren la oferta relámpago de hoy.",
                "th": "สวัสดีทุกคน ยินดีต้อนรับเข้าสู่ไลฟ์สดนะคะ ดีใจมากที่แวะเข้ามา ทักทายกันในแชทได้เลย เดี๋ยวมีดีลพิเศษมาฝากค่ะ!",
                "vi": "Xin chào mọi người, chào mừng các bạn đến với livestream hôm nay! Comment chào nhau một tiếng và xem ngay deal hot nhé!",
                "id": "Halo semuanya, selamat datang di live hari ini! Yuk absen di kolom chat dan langsung cek promo kilat kita sekarang!",
                "ja": "みなさん、ライブ配信へようこそ！ご視聴ありがとうございます。ぜひコメントで挨拶して、今日の限定セールをチェックしてくださいね！",
            },
        ),
        HotkeyItem(
            id="yellow_cart",
            key="F2",
            label="引导点击小黄车",
            description="强引导点击下方购物袋下单",
            scripts={
                "en": "Tap the little orange shopping bag at the bottom left right now to lock in our live-exclusive price before it sells out!",
                "es": "Toca ahora mismo la bolsita de compras abajo a la izquierda para asegurar el precio exclusivo del directo antes de que se agote.",
                "th": "กดตะกร้าสีเหลืองด้านล่างซ้ายได้เลยตอนนี้ เพื่อรับราคาพิเศษเฉพาะในไลฟ์ก่อนของจะหมดนะคะ!",
                "vi": "Bấm ngay vào giỏ hàng góc dưới bên trái để chốt đơn giá ưu đãi độc quyền trên live trước khi hết hàng nhé cả nhà!",
                "id": "Klik keranjang kuning di pojok kiri bawah sekarang juga buat kunci harga spesial live sebelum kehabisan!",
                "ja": "左下のショッピングバッグを今すぐタップして、配信限定の特別価格を売り切れる前にゲットしてくださいね！",
            },
        ),
        HotkeyItem(
            id="low_stock",
            key="F3",
            label="库存告急催单",
            description="制造紧迫感促成即时转化",
            scripts={
                "en": "Quick heads up—we only have a few units left at this flash price! Grab yours now because we can't restock this deal tonight.",
                "es": "¡Aviso rápido! Solo quedan muy pocas unidades a este precio relámpago. Haz tu pedido ya porque esta oferta no vuelve hoy.",
                "th": "แจ้งด่วนเลยค่ะ ตอนนี้สต็อกราคานี้เหลือไม่กี่ชิ้นสุดท้ายแล้ว รีบกดสั่งเลยนะคะ หมดรอบนี้ไม่เติมแล้วค่ะ!",
                "vi": "Thông báo gấp ạ, số lượng giá flash sale chỉ còn vài chiếc cuối cùng thôi! Chốt nhanh kẻo lỡ đợt này không về thêm đâu ạ!",
                "id": "Info cepat ya, stok harga promo tinggal beberapa pcs terakhir aja! Buruan checkout sekarang sebelum kehabisan malam ini!",
                "ja": "速報です！この特別価格の在庫は残りわずかとなっています。今夜の再入荷はありませんのでお早めにどうぞ！",
            },
        ),
        HotkeyItem(
            id="shipping_policy",
            key="F4",
            label="解释包邮/退换政策",
            description="打消物流与售后顾虑",
            scripts={
                "en": "Don't worry about shipping—orders over the threshold ship free with fast tracking, and you're covered by our easy hassle-free return policy!",
                "es": "No te preocupes por el envío: tenemos envío rápido gratis en pedidos calificados y devolución fácil sin complicaciones.",
                "th": "ไม่ต้องกังวลเรื่องค่าส่งเลยค่ะ ออเดอร์ถึงยอดส่งฟรีพร้อมเลขพัสดุ และรับประกันเปลี่ยนคืนได้ง่ายๆ สบายใจได้เลย!",
                "vi": "Cả nhà yên tâm về vận chuyển nhé, đơn đạt ngưỡng được freeship giao nhanh và hỗ trợ đổi trả cực kỳ dễ dàng ạ!",
                "id": "Tenang soal ongkir ya, pesanan yang memenuhi syarat gratis ongkir pengiriman cepat dan ada garansi retur yang gampang banget!",
                "ja": "送料はご安心ください！対象金額以上で送料無料・追跡付きスピード配送、さらに安心の簡単返品保証も付いています！",
            },
        ),
        HotkeyItem(
            id="thank_follow",
            key="F5",
            label="感谢关注",
            description="感谢下单与点关注留存粉丝",
            scripts={
                "en": "Thank you so much for the orders and follows! Hit that follow button so you never miss our next live giveaway and exclusive drops!",
                "es": "¡Muchísimas gracias por sus pedidos y por seguirnos! Toquen el botón de seguir para no perderse los próximos sorteos y ofertas.",
                "th": "ขอบคุณทุกออเดอร์และทุกการติดตามมากๆ เลยนะคะ กดติดตามช่องไว้ได้เลย จะได้ไม่พลาดโปรดีๆ ในไลฟ์หน้าค่ะ!",
                "vi": "Cảm ơn cả nhà rất nhiều vì đã đặt hàng và follow kênh! Bấm theo dõi ngay để không bỏ lỡ deal hời ở các buổi live tiếp theo nhé!",
                "id": "Makasih banyak buat yang sudah order dan follow! Jangan lupa klik tombol follow biar nggak ketinggalan promo live berikutnya!",
                "ja": "たくさんのご注文とフォローありがとうございます！次回の限定セールやお得情報を見逃さないよう、ぜひフォローしてくださいね！",
            },
        ),
    ]


def get_asr_settings() -> Dict[str, object]:
    provider = os.getenv("ASR_PROVIDER", "local").strip().lower() or "local"
    raw_dir = os.getenv("LOCAL_ASR_MODEL_DIR", "backend/models/sense-voice-small").strip()
    model_dir = Path(raw_dir)
    if not model_dir.is_absolute():
        model_dir = PROJECT_ROOT / model_dir
    num_threads = int(os.getenv("LOCAL_ASR_NUM_THREADS", "6"))
    return {
        "provider": provider,
        "local_model_dir": model_dir,
        "local_num_threads": num_threads,
    }


def _is_local_asr_ready(model_dir: Path) -> bool:
    model_path = model_dir / "model.int8.onnx"
    tokens_path = model_dir / "tokens.txt"
    try:
        return (
            model_path.is_file()
            and tokens_path.is_file()
            and model_path.stat().st_size > 10_000_000
        )
    except OSError:
        return False


def get_tts_settings() -> Dict[str, object]:
    engine = os.getenv("DEFAULT_TTS_ENGINE", "local").strip().lower() or "local"
    raw_dir = os.getenv("LOCAL_TTS_MODEL_DIR", "backend/models/kokoro-v1.0").strip()
    model_dir = Path(raw_dir)
    if not model_dir.is_absolute():
        model_dir = PROJECT_ROOT / model_dir
    num_threads = int(os.getenv("LOCAL_TTS_NUM_THREADS", "6"))
    return {
        "engine": engine,
        "local_model_dir": model_dir,
        "local_num_threads": num_threads,
    }


def _is_local_tts_ready(model_dir: Path) -> bool:
    try:
        return (
            (model_dir / "kokoro-v1.0.onnx").is_file()
            and (model_dir / "voices-v1.0.bin").is_file()
        )
    except OSError:
        return False


def get_cosyvoice_settings() -> Dict[str, str]:
    return {
        "api_key": os.getenv("DASHSCOPE_API_KEY", "").strip(),
        "model": os.getenv("COSYVOICE_MODEL", "cosyvoice-v3-flash").strip() or "cosyvoice-v3-flash",
        "public_base_url": os.getenv("COSYVOICE_PUBLIC_BASE_URL", "").strip(),
    }


def get_api_status() -> Dict[str, object]:
    asr_cfg = get_asr_settings()
    tts_cfg = get_tts_settings()
    cosy_cfg = get_cosyvoice_settings()
    asr_provider = str(asr_cfg["provider"])
    local_ready = _is_local_asr_ready(Path(asr_cfg["local_model_dir"]))
    local_tts_ready = _is_local_tts_ready(Path(tts_cfg["local_model_dir"]))
    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    deepseek_key = os.getenv("DEEPSEEK_API_KEY", "").strip()

    missing = []
    if asr_provider == "local":
        if not local_ready:
            missing.append("LOCAL_ASR_MODEL")
        if not deepseek_key:
            missing.append("DEEPSEEK_API_KEY")
        ready = bool(local_ready and deepseek_key)
        asr_label = "本地离线 SenseVoice"
    else:
        if not groq_key:
            missing.append("GROQ_API_KEY")
        if not deepseek_key:
            missing.append("DEEPSEEK_API_KEY")
        ready = bool(groq_key and deepseek_key)
        asr_label = "Groq Whisper"

    llm_cfg = get_fast_llm_settings()

    return {
        "asr_provider": asr_provider,
        "asr_label": asr_label,
        "local_asr_ready": local_ready,
        "local_tts_ready": local_tts_ready,
        "groq_configured": bool(groq_key),
        "deepseek_configured": bool(deepseek_key),
        "dashscope_configured": bool(cosy_cfg["api_key"]),
        "cosyvoice_model": cosy_cfg["model"],
        "cosyvoice_public_base_url_configured": bool(cosy_cfg["public_base_url"]),
        "llm_provider": llm_cfg["provider"],
        "llm_model": llm_cfg["model"],
        "ready": ready,
        "missing_keys": missing,
        "env_path": str(ENV_PATH),
    }


def get_groq_settings() -> Dict[str, str]:
    return {
        "api_key": os.getenv("GROQ_API_KEY", "").strip(),
        "base_url": os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1").strip(),
        "model": os.getenv("GROQ_ASR_MODEL", "whisper-large-v3-turbo").strip(),
    }


def get_deepseek_settings() -> Dict[str, str]:
    return {
        "api_key": os.getenv("DEEPSEEK_API_KEY", "").strip(),
        "base_url": os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1").strip(),
        "model": os.getenv("DEEPSEEK_MODEL", "deepseek-chat").strip(),
    }


def get_fast_llm_settings() -> Dict[str, object]:
    provider = os.getenv("LLM_PROVIDER", "auto").strip().lower() or "auto"
    dashscope_key = os.getenv("DASHSCOPE_API_KEY", "").strip()
    qwen_base_url = os.getenv(
        "QWEN_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"
    ).strip()
    qwen_model = os.getenv("QWEN_MODEL", "qwen-flash").strip() or "qwen-flash"
    ds = get_deepseek_settings()

    if provider == "qwen" or (provider == "auto" and dashscope_key):
        return {
            "provider": "qwen",
            "api_key": dashscope_key,
            "base_url": qwen_base_url,
            "model": qwen_model,
            "extra_body": {"enable_thinking": False},
        }
    return {
        "provider": "deepseek",
        "api_key": ds["api_key"],
        "base_url": ds["base_url"],
        "model": ds["model"],
        "extra_body": None,
    }
