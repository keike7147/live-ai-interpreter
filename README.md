# 跨境直播 AI 实时同传中控工作台 (MVP)

面向国内 TikTok / 海外电商直播主播的低延迟 AI 实时同传工作台：实时采集主播中文语音，经 VAD 断句后通过 Groq `whisper-large-v3-turbo` 极速识别，结合当前直播间「商品知识库」由 DeepSeek (`deepseek-chat`) 润色翻译成地道有感染力的外语带货口语，再使用 `edge-tts` 合成语音并精准路由至虚拟声卡（如 VB-Cable `CABLE Input`），供 OBS / TikTok Live Studio 直接推流。

## 架构概览

- **后端引擎** (`backend/`): Python + FastAPI + WebSocket + `sounddevice` + `miniaudio` + `edge-tts` + OpenAI SDK (Groq & DeepSeek)
- **前端工作台** (`frontend/`): Vue 3 + Vite + TailwindCSS v4 + Lucide Icons
- **通信链路**: REST 控制接口 + `/ws` 实时状态、音量 VU、流式翻译字幕、全链路延迟指标推送

## 快速配置 (`.env`)

在项目根目录的 `.env` 中填入以下两个 API Key：

```env
GROQ_API_KEY=你的_Groq_API_Key
DEEPSEEK_API_KEY=你的_DeepSeek_API_Key
```

> 提示：即使暂未填写上述 Key，工作台的声卡枚举、输出测试以及 **F1~F5 一键促单快捷话术（Edge-TTS 直出）** 也可直接运行测试。

## 启动方式

### 1. 启动后端
```powershell
cd e:\反重力-跨境\backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### 2. 启动前端
```powershell
cd e:\反重力-跨境\frontend
npm run dev -- --host 127.0.0.1 --port 5173
```

访问前端工作台：http://127.0.0.1:5173

## 虚拟声卡推流接入指南 (VB-Cable → OBS / TikTok Live Studio)

1. 安装 [VB-CABLE Virtual Audio Device](https://vb-audio.com/Cable/) 并重启音频服务。
2. 在本工作台顶部「音频输出设备」下拉框中选择 **`CABLE Input (VB-Audio Virtual Cable)`**（界面会自动标记为「虚拟声卡」）。
3. 在 OBS Studio 或 TikTok Live Studio 中添加音频输入源，选择 **`CABLE Output (VB-Audio Virtual Cable)`** 作为直播间外语配音轨。
4. 若需自己同时监听，可在 Windows 声音设置或 OBS 音频高级属性中开启监听。
