<script setup>
import { computed } from 'vue'
import {
  Mic,
  MicOff,
  Radio,
  RefreshCw,
  Volume2,
  AlertTriangle,
  CheckCircle2,
  Globe,
  UserCheck,
  Wifi,
  WifiOff,
} from 'lucide-vue-next'

const props = defineProps({
  connected: Boolean,
  running: Boolean,
  loadingSession: Boolean,
  audioMode: { type: String, default: 'local' },
  config: { type: Object, required: true },
  apiStatus: { type: Object, required: true },
  devices: { type: Object, required: true },
  languages: { type: Array, required: true },
  currentVoices: { type: Array, required: true },
  audioLevel: { type: Object, required: true },
})

const emit = defineEmits([
  'toggle-session',
  'set-audio-mode',
  'update-config',
  'refresh-devices',
  'test-audio-output',
])

const meterPercent = computed(() => {
  const rms = props.audioLevel?.rms || 0
  // Map RMS (0 ~ 0.12) onto 0~100% logarithmically for natural VU feel
  const scaled = Math.min(1, Math.sqrt(rms / 0.12))
  return Math.round(scaled * 100)
})

const thresholdPercent = computed(() => {
  const th = props.config?.vad_energy_threshold || 0.015
  const scaled = Math.min(1, Math.sqrt(th / 0.12))
  return Math.round(scaled * 100)
})

function onLangChange(e) {
  emit('update-config', { target_lang: e.target.value })
}

function onModeChange(e) {
  emit('update-config', { translation_mode: e.target.value })
}

function onVoiceChange(e) {
  emit('update-config', { voice: e.target.value })
}

function onTtsEngineChange(e) {
  emit('update-config', { tts_engine: e.target.value })
}

function onInputDeviceChange(e) {
  const val = e.target.value === '' ? null : Number(e.target.value)
  emit('update-config', { input_device_id: val })
}

function onOutputDeviceChange(e) {
  const val = e.target.value === '' ? null : Number(e.target.value)
  emit('update-config', { output_device_id: val })
}

function formatDeviceLabel(dev) {
  const prefix = dev.is_virtual ? '[虚拟声卡] ' : ''
  const suffix = dev.is_default ? ' (默认)' : ''
  return `${prefix}${dev.name}${suffix}`
}
</script>

<template>
  <header class="shrink-0 border-b border-slate-800/90 bg-[#0D1322]/95 px-4 py-2.5 backdrop-blur-md">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <!-- Brand + Live Status + Main Switch -->
      <div class="flex items-center gap-3">
        <div class="flex items-center gap-2.5">
          <div
            class="flex h-9 w-9 items-center justify-center rounded-xl border border-indigo-500/30 bg-indigo-500/15 text-indigo-400 shadow-inner"
          >
            <Radio class="h-5 w-5" />
          </div>
          <div>
            <div class="flex items-center gap-2">
              <h1 class="text-sm font-semibold tracking-wide text-slate-100">
                跨境直播 AI 实时同传中控台
              </h1>
              <span
                class="inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium"
                :class="
                  connected
                    ? 'bg-emerald-500/10 text-emerald-400 border border-emerald-500/20'
                    : 'bg-rose-500/10 text-rose-400 border border-rose-500/20'
                "
              >
                <Wifi v-if="connected" class="h-3 w-3" />
                <WifiOff v-else class="h-3 w-3" />
                {{ connected ? 'WS在线' : '重连中' }}
              </span>
            </div>
            <div class="mt-0.5 flex items-center gap-2 text-[11px] text-slate-400">
              <span class="inline-flex items-center gap-1.5">
                <span
                  class="h-2 w-2 rounded-full"
                  :class="
                    running
                      ? 'bg-emerald-400 shadow-[0_0_8px_#34d399] animate-pulse'
                      : 'bg-slate-500'
                  "
                ></span>
                <span :class="running ? 'text-emerald-300 font-medium' : 'text-slate-400'">
                  {{ running ? '监听中 · 实时流式同传' : '已暂停 · 待机中' }}
                </span>
              </span>
              <!-- Mini Live VU Meter -->
              <div
                class="relative ml-1 h-2 w-24 overflow-hidden rounded-full bg-slate-800/90 border border-slate-700/60"
                title="麦克风实时音量能量 vs VAD 触发阈值"
              >
                <div
                  class="h-full transition-all duration-75"
                  :class="audioLevel.is_speaking ? 'bg-emerald-400' : 'bg-sky-500/70'"
                  :style="{ width: `${meterPercent}%` }"
                ></div>
                <div
                  class="absolute top-0 bottom-0 w-0.5 bg-amber-400/90"
                  :style="{ left: `${thresholdPercent}%` }"
                ></div>
              </div>
              <span
                v-if="running && audioLevel.suppressed"
                class="rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] text-amber-300 border border-amber-500/30"
              >
                播报防回声中
              </span>
              <span
                v-else-if="running && audioLevel.is_speaking"
                class="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] text-emerald-300 border border-emerald-500/30"
              >
                正在收音...
              </span>
            </div>
          </div>
        </div>

        <button
          type="button"
          :disabled="loadingSession"
          @click="emit('toggle-session')"
          class="ml-2 inline-flex cursor-pointer items-center gap-2 rounded-xl px-4 py-2 text-xs font-semibold transition-all shadow-sm disabled:opacity-60"
          :class="
            running
              ? 'bg-rose-500/90 hover:bg-rose-500 text-white shadow-rose-500/20'
              : 'bg-emerald-500 hover:bg-emerald-400 text-slate-950 shadow-emerald-500/20'
          "
        >
          <MicOff v-if="running" class="h-4 w-4" />
          <Mic v-else class="h-4 w-4" />
          <span>{{ running ? '停止同传' : '开启实时同传' }}</span>
        </button>
      </div>

      <!-- Selectors: Language, Voice, Mic In, Cable Out, API Status -->
      <div class="flex flex-wrap items-center gap-2">
        <!-- Target Language -->
        <label class="flex items-center gap-1.5 rounded-lg border border-slate-700/80 bg-slate-900/80 px-2.5 py-1.5 text-xs">
          <Globe class="h-3.5 w-3.5 text-sky-400 shrink-0" />
          <span class="text-slate-400 shrink-0">语种</span>
          <select
            :value="config.target_lang"
            @change="onLangChange"
            class="bg-transparent text-slate-100 font-medium focus:outline-none cursor-pointer"
          >
            <option
              v-for="lang in languages"
              :key="lang.code"
              :value="lang.code"
              class="bg-slate-900 text-slate-100"
            >
              {{ lang.flag }} {{ lang.name }} ({{ lang.native }})
            </option>
          </select>
        </label>

        <!-- Translation Mode Selector -->
        <label
          class="flex items-center gap-1.5 rounded-lg border border-slate-700/80 bg-slate-900/80 px-2.5 py-1.5 text-xs"
          title="真人母语：忠实原意但用地道老外口语和缩写表达；严格直译：逐字贴近原话；带货润色：按电商带货风格"
        >
          <span class="text-slate-400 shrink-0">模式</span>
          <select
            :value="config.translation_mode || 'native'"
            @change="onModeChange"
            class="bg-transparent text-slate-100 font-medium focus:outline-none cursor-pointer"
          >
            <option value="native" class="bg-slate-900 text-slate-100">真人母语（推荐）</option>
            <option value="faithful" class="bg-slate-900 text-slate-100">严格直译</option>
            <option value="ecommerce" class="bg-slate-900 text-slate-100">带货润色</option>
          </select>
        </label>

        <!-- Voice Selector -->
        <label class="flex items-center gap-1.5 rounded-lg border border-slate-700/80 bg-slate-900/80 px-2.5 py-1.5 text-xs">
          <UserCheck class="h-3.5 w-3.5 text-violet-400 shrink-0" />
          <span class="text-slate-400 shrink-0">音色</span>
          <select
            :value="config.voice"
            @change="onVoiceChange"
            class="max-w-[190px] bg-transparent text-slate-100 font-medium focus:outline-none cursor-pointer truncate"
          >
            <option
              v-for="v in currentVoices"
              :key="v.id"
              :value="v.id"
              class="bg-slate-900 text-slate-100"
            >
              {{ v.badge || (v.gender === 'female' ? '♀' : '♂') }} {{ v.name }}
            </option>
          </select>
        </label>

        <!-- TTS Engine Selector -->
        <label
          class="flex items-center gap-1.5 rounded-lg border border-slate-700/80 bg-slate-900/80 px-2.5 py-1.5 text-xs"
          title="基于 RTX 5060 Ti 本地运行 Kokoro-82M 拟人神经语音；未覆盖语种自动使用云端 Edge-TTS"
        >
          <span class="text-slate-400 shrink-0">合成</span>
          <select
            :value="config.tts_engine || 'local'"
            @change="onTtsEngineChange"
            class="bg-transparent text-slate-100 font-medium focus:outline-none cursor-pointer"
          >
            <option value="local" class="bg-slate-900 text-slate-100">Kokoro GPU 拟人 (~0.15s)</option>
            <option value="cosyvoice" class="bg-slate-900 text-slate-100">百炼 CosyVoice (本人音色)</option>
            <option value="edge" class="bg-slate-900 text-slate-100">云端 Edge-TTS</option>
          </select>
        </label>

        <!-- Audio Mode Toggle: Local PC Audio vs Remote Browser Audio -->
        <div
          class="flex items-center rounded-lg border border-slate-700/80 bg-slate-900/90 p-0.5 text-[11px]"
          title="主机声卡：在主播电脑本机用虚拟声卡；远程浏览器：试用主播用自己的手机/电脑浏览器直接收音播报"
        >
          <button
            type="button"
            @click="emit('set-audio-mode', 'local')"
            class="cursor-pointer rounded-md px-2 py-1 font-medium transition"
            :class="
              audioMode === 'local'
                ? 'bg-sky-500/20 text-sky-200 border border-sky-500/30'
                : 'text-slate-400 hover:text-slate-200'
            "
          >
            💻 本机声卡
          </button>
          <button
            type="button"
            @click="emit('set-audio-mode', 'browser')"
            class="cursor-pointer rounded-md px-2 py-1 font-medium transition"
            :class="
              audioMode === 'browser'
                ? 'bg-violet-500/20 text-violet-200 border border-violet-500/30'
                : 'text-slate-400 hover:text-slate-200'
            "
          >
            📱 远程浏览器
          </button>
        </div>

        <template v-if="audioMode === 'local'">
          <!-- Input Mic -->
          <div class="flex items-center gap-1 rounded-lg border border-slate-700/80 bg-slate-900/80 px-2.5 py-1.5 text-xs">
            <Mic class="h-3.5 w-3.5 text-emerald-400 shrink-0" />
            <span class="text-slate-400 shrink-0">采集</span>
            <select
              :value="config.input_device_id ?? ''"
              @change="onInputDeviceChange"
              class="max-w-[170px] bg-transparent text-slate-100 focus:outline-none cursor-pointer truncate"
            >
              <option v-if="!devices.inputs?.length" value="" class="bg-slate-900">
                未检测到麦克风
              </option>
              <option
                v-for="dev in devices.inputs"
                :key="dev.id"
                :value="dev.id"
                class="bg-slate-900 text-slate-100"
              >
                {{ formatDeviceLabel(dev) }}
              </option>
            </select>
          </div>

          <!-- Output Virtual Cable / Speaker -->
          <div class="flex items-center gap-1 rounded-lg border border-slate-700/80 bg-slate-900/80 px-2.5 py-1.5 text-xs">
            <Volume2 class="h-3.5 w-3.5 text-amber-400 shrink-0" />
            <span class="text-slate-400 shrink-0">输出</span>
            <select
              :value="config.output_device_id ?? ''"
              @change="onOutputDeviceChange"
              class="max-w-[195px] bg-transparent text-slate-100 focus:outline-none cursor-pointer truncate"
            >
              <option v-if="!devices.outputs?.length" value="" class="bg-slate-900">
                未检测到输出设备
              </option>
              <option
                v-for="dev in devices.outputs"
                :key="dev.id"
                :value="dev.id"
                class="bg-slate-900 text-slate-100"
              >
                {{ formatDeviceLabel(dev) }}
              </option>
            </select>
          </div>

          <!-- Refresh Devices -->
          <button
            type="button"
            @click="emit('refresh-devices')"
            title="刷新本地声卡与虚拟声卡列表"
            class="inline-flex cursor-pointer items-center justify-center rounded-lg border border-slate-700/80 bg-slate-900/80 p-1.5 text-slate-300 hover:bg-slate-800 hover:text-white transition"
          >
            <RefreshCw class="h-3.5 w-3.5" />
          </button>
        </template>

        <div
          v-else
          class="inline-flex items-center gap-1.5 rounded-lg border border-violet-500/30 bg-violet-500/10 px-2.5 py-1.5 text-xs text-violet-200"
          title="远程浏览器模式：自动使用当前打开网页这台设备的麦克风收中文，并从这台设备的耳机/直播线输出外语"
        >
          <Mic class="h-3.5 w-3.5 text-violet-300 shrink-0" />
          <span>当前设备麦克风 → 耳机/直播线输出</span>
        </div>

        <button
          type="button"
          @click="emit('test-audio-output')"
          title="向当前所选输出设备发送提示音测试通路"
          class="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-amber-500/30 bg-amber-500/10 px-2.5 py-1.5 text-xs font-medium text-amber-300 hover:bg-amber-500/20 transition"
        >
          <Volume2 class="h-3.5 w-3.5" />
          <span>测音</span>
        </button>

        <!-- API Key Status Pill -->
        <div
          class="inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium"
          :class="
            apiStatus.ready
              ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
              : 'border-amber-500/30 bg-amber-500/10 text-amber-300'
          "
          :title="
            apiStatus.ready
              ? `${apiStatus.asr_label || 'ASR'} 与 DeepSeek 已就绪`
              : `待配置项: ${(apiStatus.missing_keys || []).join(', ')}`
          "
        >
          <CheckCircle2 v-if="apiStatus.ready" class="h-3.5 w-3.5" />
          <AlertTriangle v-else class="h-3.5 w-3.5" />
          <span>
            {{
              apiStatus.ready
                ? (apiStatus.asr_provider === 'local' ? '本地ASR + DeepSeek 就绪' : 'API 已就绪')
                : '待配置 .env Key'
            }}
          </span>
        </div>
      </div>
    </div>
  </header>
</template>
