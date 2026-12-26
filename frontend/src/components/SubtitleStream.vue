<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import {
  ArrowRight,
  Clock,
  Play,
  Send,
  Sparkles,
  Trash2,
  Volume2,
  SlidersHorizontal,
  ShieldCheck,
  RotateCcw,
} from 'lucide-vue-next'

const props = defineProps({
  utterances: { type: Array, required: true },
  config: { type: Object, required: true },
  audioLevel: { type: Object, required: true },
})

const emit = defineEmits(['replay', 'clear', 'send-manual', 'update-config'])

const manualInput = ref('')
const sendingManual = ref(false)
const scrollContainer = ref(null)

watch(
  () => props.utterances.length,
  async () => {
    await nextTick()
    if (scrollContainer.value) {
      scrollContainer.value.scrollTop = scrollContainer.value.scrollHeight
    }
  }
)

const avgLatencyMs = computed(() => {
  const completed = props.utterances.filter(
    (u) => u.source === 'mic' && u.metrics?.total_ms > 0
  )
  if (!completed.length) return null
  const sum = completed.reduce((acc, u) => acc + u.metrics.total_ms, 0)
  return Math.round(sum / completed.length)
})

function statusBadge(status) {
  switch (status) {
    case 'recognizing':
      return { text: 'ASR 识别中...', cls: 'bg-sky-500/15 text-sky-300 border-sky-500/30 animate-pulse' }
    case 'translating':
      return { text: 'DeepSeek 润色中...', cls: 'bg-indigo-500/15 text-indigo-300 border-indigo-500/30 animate-pulse' }
    case 'synthesizing':
      return { text: 'TTS 合成中...', cls: 'bg-violet-500/15 text-violet-300 border-violet-500/30 animate-pulse' }
    case 'queued':
      return { text: '排队播报', cls: 'bg-amber-500/15 text-amber-300 border-amber-500/30' }
    case 'playing':
      return { text: '声卡播报中', cls: 'bg-emerald-500/20 text-emerald-300 border-emerald-500/40' }
    case 'done':
      return { text: '已完成', cls: 'bg-slate-800 text-slate-300 border-slate-700' }
    case 'error':
      return { text: '异常', cls: 'bg-rose-500/15 text-rose-300 border-rose-500/30' }
    default:
      return { text: status, cls: 'bg-slate-800 text-slate-400 border-slate-700' }
  }
}

function sourceTag(u) {
  if (u.source === 'hotkey') return `快捷话术 ${u.hotkey_key || ''}`
  if (u.source === 'manual') return '文字测试'
  return '麦克风同传'
}

function emotionBadgeClass(code) {
  switch (code) {
    case 'happy':
      return 'border-amber-500/35 bg-amber-500/15 text-amber-300'
    case 'surprised':
    case 'excited':
      return 'border-rose-500/35 bg-rose-500/15 text-rose-300'
    case 'angry':
      return 'border-orange-500/35 bg-orange-500/15 text-orange-300'
    case 'sad':
      return 'border-indigo-500/35 bg-indigo-500/15 text-indigo-300'
    case 'question':
      return 'border-sky-500/35 bg-sky-500/15 text-sky-300'
    default:
      return 'border-slate-700 bg-slate-800/80 text-slate-400'
  }
}

function totalLatencyColor(ms) {
  if (!ms) return 'text-slate-400 bg-slate-800/80 border-slate-700'
  if (ms <= 1400) return 'text-emerald-300 bg-emerald-500/15 border-emerald-500/30'
  if (ms <= 2400) return 'text-amber-300 bg-amber-500/15 border-amber-500/30'
  return 'text-rose-300 bg-rose-500/15 border-rose-500/30'
}

async function handleManualSubmit() {
  const text = manualInput.value.trim()
  if (!text || sendingManual.value) return
  sendingManual.value = true
  try {
    manualInput.value = ''
    await emit('send-manual', text)
  } finally {
    sendingManual.value = false
  }
}

function onThresholdChange(e) {
  emit('update-config', { vad_energy_threshold: Number(e.target.value) })
}

function onSilenceChange(e) {
  emit('update-config', { vad_silence_duration: Number(e.target.value) })
}
</script>

<template>
  <section class="flex h-full min-h-0 flex-col rounded-2xl border border-slate-800/90 bg-[#0D1322]/90 shadow-xl">
    <!-- Section Header + Inline VAD Controls -->
    <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800/80 px-4 py-3">
      <div class="flex items-center gap-2.5">
        <Sparkles class="h-4 w-4 text-sky-400" />
        <h2 class="text-sm font-semibold text-slate-100">实时同传字幕流</h2>
        <span class="rounded-md bg-slate-800 px-2 py-0.5 text-[11px] text-slate-400">
          {{ utterances.length }} 条
        </span>
        <span
          v-if="avgLatencyMs !== null"
          class="inline-flex items-center gap-1 rounded-md border border-emerald-500/25 bg-emerald-500/10 px-2 py-0.5 text-[11px] font-medium text-emerald-300"
        >
          <Clock class="h-3 w-3" />
          均值 {{ avgLatencyMs }} ms
        </span>
      </div>

      <div class="flex flex-wrap items-center gap-2.5 text-[11px] text-slate-400">
        <div class="flex items-center gap-1.5" title="调节麦克风静音检测能量阈值，环境嘈杂时可适当调高">
          <SlidersHorizontal class="h-3.5 w-3.5 text-slate-400" />
          <span>VAD</span>
          <input
            type="range"
            min="0.005"
            max="0.06"
            step="0.003"
            :value="config.vad_energy_threshold"
            @change="onThresholdChange"
            class="w-16 accent-sky-400 cursor-pointer"
          />
          <span class="font-mono text-[10px] text-slate-300" title="当前音量 / 触发阈值">
            音量 {{ Number(audioLevel.rms || 0).toFixed(3) }} / {{ Number(config.vad_energy_threshold).toFixed(3) }}
          </span>
          <button
            type="button"
            @click="emit('update-config', { vad_energy_threshold: 0.015 })"
            title="重置 VAD 阈值为推荐值 0.015"
            class="inline-flex cursor-pointer items-center gap-0.5 rounded border border-slate-700 bg-slate-900 px-1.5 py-0.5 text-[10px] text-slate-300 hover:bg-slate-800 hover:text-white transition"
          >
            <RotateCcw class="h-2.5 w-2.5" />
            <span>重置</span>
          </button>
        </div>

        <label class="flex items-center gap-1" title="说话停顿超过该时长即触发断句翻译">
          <span>停顿</span>
          <select
            :value="config.vad_silence_duration"
            @change="onSilenceChange"
            class="rounded border border-slate-700 bg-slate-900 px-1.5 py-0.5 text-slate-200 focus:outline-none cursor-pointer"
          >
            <option :value="0.15">0.15s</option>
            <option :value="0.18">0.18s</option>
            <option :value="0.25">0.25s</option>
            <option :value="0.35">0.35s</option>
            <option :value="0.5">0.50s</option>
          </select>
        </label>

        <button
          type="button"
          @click="emit('update-config', { echo_guard: !config.echo_guard })"
          title="开启后在播报外语期间自动暂停收音，防止手机外放或音箱声音回灌麦克风；戴耳机直播想边播边说时可关闭"
          class="inline-flex cursor-pointer items-center gap-1 rounded-lg border px-2 py-1 transition"
          :class="
            config.echo_guard
              ? 'border-emerald-500/35 bg-emerald-500/10 text-emerald-300'
              : 'border-slate-700/80 bg-slate-900/70 text-slate-400 hover:text-slate-200'
          "
        >
          <ShieldCheck class="h-3 w-3" />
          <span>防回声</span>
        </button>

        <button
          type="button"
          @click="emit('clear')"
          class="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-slate-700/80 bg-slate-900/70 px-2 py-1 text-slate-400 hover:border-slate-600 hover:text-slate-200 transition"
        >
          <Trash2 class="h-3 w-3" />
          <span>清空</span>
        </button>
      </div>
    </div>

    <!-- Scrollable Cards -->
    <div ref="scrollContainer" class="flex-1 min-h-0 overflow-y-auto p-4 space-y-3">
      <div
        v-if="!utterances.length"
        class="flex h-full flex-col items-center justify-center rounded-xl border border-dashed border-slate-800 bg-slate-900/30 p-8 text-center"
      >
        <Volume2 class="h-9 w-9 text-slate-600 mb-3" />
        <p class="text-sm font-medium text-slate-300">等待主播开口说话</p>
        <p class="mt-1.5 max-w-md text-xs leading-relaxed text-slate-500">
          点击顶部「开启实时同传」后直接说中文，系统将在 <span class="text-slate-300 font-mono">1 秒内</span>
          按原话同频译成外语播报；也可在下方输入中文测试，或按 <span class="text-slate-300 font-mono">F1~F5</span> 播报常用快捷话术。
        </p>
      </div>

      <article
        v-for="u in utterances"
        :key="u.id"
        class="rounded-xl border border-slate-800/90 bg-[#121A2D]/90 p-3.5 transition-all hover:border-slate-700"
        :class="u.status === 'playing' ? 'ring-1 ring-emerald-500/40 border-emerald-500/40' : ''"
      >
        <!-- Card Top Meta -->
        <div class="flex items-center justify-between gap-2 mb-2">
          <div class="flex items-center gap-2 text-[11px]">
            <span class="font-mono text-slate-500">{{ u.timestamp }}</span>
            <span class="rounded bg-slate-800 px-1.5 py-0.5 text-slate-300">
              {{ sourceTag(u) }}
            </span>
            <span
              class="rounded border px-1.5 py-0.5 font-medium"
              :class="statusBadge(u.status).cls"
            >
              {{ statusBadge(u.status).text }}
            </span>
            <span
              v-if="u.emotion?.label"
              class="rounded border px-1.5 py-0.5 font-medium"
              :class="emotionBadgeClass(u.emotion.code)"
              title="SenseVoice 实时识别到的主播说话情绪"
            >
              {{ u.emotion.label }}
            </span>
          </div>

          <button
            v-if="u.translated_text"
            type="button"
            @click="emit('replay', u.id)"
            class="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-sky-500/30 bg-sky-500/10 px-2.5 py-1 text-[11px] font-medium text-sky-300 hover:bg-sky-500/20 transition"
          >
            <Play class="h-3 w-3 fill-current" />
            <span>重播外语</span>
          </button>
        </div>

        <!-- Original Chinese + Arrow + Translated Foreign Speech -->
        <div class="space-y-2">
          <div class="flex items-start gap-2 text-xs text-slate-300">
            <span class="shrink-0 rounded bg-slate-800/90 px-1.5 py-0.5 text-[10px] font-medium text-slate-400">
              中文
            </span>
            <p class="leading-relaxed">
              {{ u.original_text || '正在识别语音内容...' }}
            </p>
          </div>

          <div class="flex items-start gap-2 rounded-lg bg-slate-950/60 px-3 py-2.5 border border-slate-800/70">
            <ArrowRight class="mt-0.5 h-4 w-4 shrink-0 text-sky-400" />
            <p class="text-[15px] font-medium leading-relaxed text-slate-50">
              <template v-if="u.translated_text">
                {{ u.translated_text }}
                <span v-if="u.status === 'translating'" class="typing-cursor"></span>
              </template>
              <span v-else class="text-xs font-normal text-slate-500">
                {{ u.status === 'error' ? u.error : '正在生成地道带货外语话术...' }}
              </span>
            </p>
          </div>

          <p v-if="u.error && u.translated_text" class="text-xs text-rose-400">
            {{ u.error }}
          </p>
        </div>

        <!-- Latency Breakdown Footer -->
        <div class="mt-2.5 flex flex-wrap items-center justify-between gap-2 text-[11px]">
          <div class="flex flex-wrap items-center gap-1.5 font-mono text-slate-400">
            <span class="rounded bg-slate-900 px-1.5 py-0.5 border border-slate-800">
              ASR {{ u.metrics?.asr_ms ?? 0 }}ms
            </span>
            <span>+</span>
            <span class="rounded bg-slate-900 px-1.5 py-0.5 border border-slate-800">
              翻译 {{ u.metrics?.llm_ms ?? 0 }}ms
            </span>
            <span>+</span>
            <span class="rounded bg-slate-900 px-1.5 py-0.5 border border-slate-800">
              TTS {{ u.metrics?.tts_ms ?? 0 }}ms
            </span>
          </div>

          <span
            class="rounded-md border px-2 py-0.5 font-mono font-semibold"
            :class="totalLatencyColor(u.metrics?.total_ms)"
            title="从说话结束到首段外语语音准备播报的端到端延迟"
          >
            首音延迟 {{ u.metrics?.total_ms ?? 0 }} ms
          </span>
        </div>
      </article>
    </div>

    <!-- Bottom Quick Text Test Bar -->
    <form
      @submit.prevent="handleManualSubmit"
      class="flex items-center gap-2 border-t border-slate-800/80 bg-slate-950/50 px-4 py-2.5 rounded-b-2xl"
    >
      <input
        v-model="manualInput"
        type="text"
        placeholder="输入中文测试实时同传（例：你好，很高兴认识大家！）..."
        class="flex-1 rounded-xl border border-slate-700/80 bg-slate-900/90 px-3 py-2 text-xs text-slate-100 placeholder:text-slate-500 focus:border-sky-500 focus:outline-none"
      />
      <button
        type="submit"
        :disabled="!manualInput.trim() || sendingManual"
        class="inline-flex cursor-pointer items-center gap-1.5 rounded-xl bg-sky-500 px-3.5 py-2 text-xs font-semibold text-slate-950 hover:bg-sky-400 disabled:opacity-40 transition"
      >
        <Send class="h-3.5 w-3.5" />
        <span>翻译并播报</span>
      </button>
    </form>
  </section>
</template>
