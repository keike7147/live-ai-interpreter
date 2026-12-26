<script setup>
import { computed, onBeforeUnmount, ref } from 'vue'
import {
  AudioWaveform,
  Check,
  ExternalLink,
  Link2,
  Mic,
  Play,
  RefreshCw,
  Square,
  Trash2,
  Upload,
} from 'lucide-vue-next'

const props = defineProps({
  apiStatus: { type: Object, required: true },
  config: { type: Object, required: true },
  clonedVoices: { type: Array, required: true },
})

const emit = defineEmits([
  'clone-voice',
  'bind-voice',
  'delete-voice',
  'test-voice',
  'sync-voices',
  'update-config',
])

const mode = ref('record') // 'record' | 'bind'

// Record / Upload clone form
const voiceName = ref('')
const audioUrl = ref('')
const selectedFile = ref(null)
const selectedFilename = ref('')
const targetModel = ref('cosyvoice-v3-flash')
const cloning = ref(false)

// Browser MediaRecorder state
const isRecording = ref(false)
const recordSeconds = ref(0)
const previewUrl = ref('')
let mediaRecorder = null
let recordChunks = []
let recordStream = null
let recordTimer = null

// Quick bind form
const bindName = ref('')
const bindVoiceId = ref('')
const bindModel = ref('cosyvoice-v3-flash')
const binding = ref(false)
const syncing = ref(false)

const testingId = ref(null)

const dashscopeReady = computed(() => Boolean(props.apiStatus?.dashscope_configured))

const formattedTimer = computed(() => {
  const sec = String(recordSeconds.value).padStart(2, '0')
  return `00:${sec}`
})

function clearRecordingPreview() {
  if (previewUrl.value) {
    URL.revokeObjectURL(previewUrl.value)
    previewUrl.value = ''
  }
}

async function startRecording() {
  if (isRecording.value) return
  clearRecordingPreview()
  selectedFile.value = null
  selectedFilename.value = ''
  recordSeconds.value = 0

  try {
    recordStream = await navigator.mediaDevices.getUserMedia({ audio: true })
  } catch (err) {
    alert(`无法打开浏览器麦克风：${err?.message || err}`)
    return
  }

  const mimeType = MediaRecorder.isTypeSupported('audio/webm;codecs=opus')
    ? 'audio/webm;codecs=opus'
    : 'audio/webm'
  recordChunks = []
  mediaRecorder = new MediaRecorder(recordStream, { mimeType })

  mediaRecorder.ondataavailable = (e) => {
    if (e.data && e.data.size > 0) recordChunks.push(e.data)
  }

  mediaRecorder.onstop = () => {
    const blob = new Blob(recordChunks, { type: mimeType })
    selectedFile.value = blob
    selectedFilename.value = `mic_${Date.now()}.webm`
    clearRecordingPreview()
    previewUrl.value = URL.createObjectURL(blob)
    recordStream?.getTracks().forEach((t) => t.stop())
    recordStream = null
  }

  mediaRecorder.start(200)
  isRecording.value = true
  recordTimer = setInterval(() => {
    recordSeconds.value += 1
    if (recordSeconds.value >= 15) {
      stopRecording()
    }
  }, 1000)
}

function stopRecording() {
  if (!isRecording.value) return
  isRecording.value = false
  if (recordTimer) {
    clearInterval(recordTimer)
    recordTimer = null
  }
  if (mediaRecorder && mediaRecorder.state !== 'inactive') {
    mediaRecorder.stop()
  }
}

function onFileChange(e) {
  const file = e.target.files?.[0]
  if (!file) return
  clearRecordingPreview()
  selectedFile.value = file
  selectedFilename.value = file.name
  previewUrl.value = URL.createObjectURL(file)
}

async function submitClone() {
  if (cloning.value) return
  const name = voiceName.value.trim()
  if (!name) return
  cloning.value = true
  try {
    const fd = new FormData()
    fd.append('name', name)
    fd.append('audio_url', audioUrl.value.trim())
    fd.append('target_model', targetModel.value)
    if (selectedFile.value) {
      fd.append('file', selectedFile.value, selectedFilename.value || 'recording.webm')
    }
    await emit('clone-voice', fd)
    voiceName.value = ''
    audioUrl.value = ''
    selectedFile.value = null
    selectedFilename.value = ''
    clearRecordingPreview()
  } finally {
    cloning.value = false
  }
}

async function submitBind() {
  if (binding.value) return
  if (!bindName.value.trim() || !bindVoiceId.value.trim()) return
  binding.value = true
  try {
    await emit('bind-voice', {
      name: bindName.value.trim(),
      voice_id: bindVoiceId.value.trim(),
      target_model: bindModel.value,
    })
    bindName.value = ''
    bindVoiceId.value = ''
  } finally {
    binding.value = false
  }
}

function activateVoice(v) {
  emit('update-config', {
    tts_engine: 'cosyvoice',
    voice: v.voice_id,
    cloned_voice_id: v.voice_id,
  })
}

async function handleTestVoice(v) {
  testingId.value = v.id
  try {
    await emit('test-voice', {
      voice_id: v.voice_id,
      model: v.model,
      target_lang: props.config?.target_lang || 'en',
    })
  } finally {
    testingId.value = null
  }
}

async function handleSyncVoices() {
  if (syncing.value) return
  syncing.value = true
  try {
    await emit('sync-voices')
  } finally {
    syncing.value = false
  }
}

function isActiveVoice(v) {
  return props.config?.tts_engine === 'cosyvoice' && props.config?.voice === v.voice_id
}

onBeforeUnmount(() => {
  stopRecording()
  clearRecordingPreview()
})
</script>

<template>
  <section class="rounded-2xl border border-slate-800/90 bg-[#0D1322]/90 p-3.5 shadow-xl">
    <!-- Header + API Key Status -->
    <div class="flex items-center justify-between gap-2 mb-2">
      <div class="flex items-center gap-2">
        <AudioWaveform class="h-4 w-4 text-violet-400" />
        <h2 class="text-sm font-semibold text-slate-100">本人音色克隆（百炼 CosyVoice）</h2>
      </div>
      <a
        href="https://bailian.console.aliyun.com/"
        target="_blank"
        rel="noreferrer"
        class="inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] font-medium transition"
        :class="
          dashscopeReady
            ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
            : 'border-amber-500/30 bg-amber-500/10 text-amber-300 hover:bg-amber-500/20'
        "
        title="点击前往阿里云百炼控制台申请或管理 API Key"
      >
        <span>{{ dashscopeReady ? '百炼 Key 已就绪' : '获取百炼 API Key' }}</span>
        <ExternalLink class="h-3 w-3" />
      </a>
    </div>

    <!-- Mode Switch -->
    <div class="mb-2.5 grid grid-cols-2 gap-1 rounded-lg border border-slate-800 bg-slate-950/70 p-1 text-[11px]">
      <button
        type="button"
        @click="mode = 'record'"
        class="cursor-pointer rounded-md py-1 font-medium transition"
        :class="
          mode === 'record'
            ? 'bg-violet-500/20 text-violet-200 border border-violet-500/30'
            : 'text-slate-400 hover:text-slate-200'
        "
      >
        🎙️ 10秒录音 / 上传克隆
      </button>
      <button
        type="button"
        @click="mode = 'bind'"
        class="cursor-pointer rounded-md py-1 font-medium transition"
        :class="
          mode === 'bind'
            ? 'bg-violet-500/20 text-violet-200 border border-violet-500/30'
            : 'text-slate-400 hover:text-slate-200'
        "
      >
        🔗 绑定已有音色 ID
      </button>
    </div>

    <!-- Record & Clone Form -->
    <div v-if="mode === 'record'" class="space-y-2 text-xs">
      <div class="rounded-lg border border-slate-800 bg-slate-950/60 p-2.5 space-y-2">
        <p class="text-[11px] leading-relaxed text-slate-400">
          朗读参考词：<span class="text-slate-200">“大家好，欢迎来到我的直播间，今天给大家准备了非常棒的好物，点击关注不迷路！”</span>
        </p>

        <div class="flex flex-wrap items-center gap-2">
          <button
            v-if="!isRecording"
            type="button"
            @click="startRecording"
            class="inline-flex cursor-pointer items-center gap-1.5 rounded-lg bg-violet-500 px-3 py-1.5 text-[11px] font-semibold text-white hover:bg-violet-400 transition"
          >
            <Mic class="h-3.5 w-3.5" />
            <span>录制 10~15 秒人声</span>
          </button>
          <button
            v-else
            type="button"
            @click="stopRecording"
            class="inline-flex cursor-pointer items-center gap-1.5 rounded-lg bg-rose-500 px-3 py-1.5 text-[11px] font-semibold text-white hover:bg-rose-400 animate-pulse transition"
          >
            <Square class="h-3.5 w-3.5 fill-current" />
            <span>停止录音 ({{ formattedTimer }} / 00:15)</span>
          </button>

          <label
            class="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-[11px] text-slate-300 hover:bg-slate-800 transition"
          >
            <Upload class="h-3.5 w-3.5 text-sky-400" />
            <span>{{ selectedFilename ? '更换音频' : '上传 WAV/MP3' }}</span>
            <input type="file" accept="audio/*" @change="onFileChange" class="hidden" />
          </label>
        </div>

        <div v-if="previewUrl" class="flex items-center gap-2 pt-0.5">
          <audio :src="previewUrl" controls class="h-7 w-full"></audio>
        </div>
      </div>

      <div class="grid grid-cols-2 gap-2">
        <input
          v-model="voiceName"
          type="text"
          placeholder="音色名称 (如: 主播本人音)"
          class="rounded-lg border border-slate-700/80 bg-slate-900/90 px-2.5 py-1.5 text-slate-100 placeholder:text-slate-500 focus:border-violet-500 focus:outline-none"
        />
        <select
          v-model="targetModel"
          class="rounded-lg border border-slate-700/80 bg-slate-900/90 px-2 py-1.5 text-slate-200 focus:border-violet-500 focus:outline-none"
        >
          <option value="cosyvoice-v3-flash">cosyvoice-v3-flash (极速推荐)</option>
          <option value="cosyvoice-v2">cosyvoice-v2</option>
          <option value="cosyvoice-v3-plus">cosyvoice-v3-plus</option>
        </select>
      </div>

      <div class="flex items-center gap-2">
        <input
          v-model="audioUrl"
          type="text"
          placeholder="公网音频 URL（留空即可，系统会自动上传你的录音到百炼云端克隆）"
          class="flex-1 rounded-lg border border-slate-700/80 bg-slate-900/90 px-2.5 py-1.5 text-[11px] text-slate-100 placeholder:text-slate-500 focus:border-violet-500 focus:outline-none"
        />
        <button
          type="button"
          :disabled="!voiceName.trim() || (!selectedFile && !audioUrl.trim()) || cloning"
          @click="submitClone"
          class="inline-flex cursor-pointer items-center gap-1 rounded-lg bg-emerald-500 px-3 py-1.5 text-[11px] font-semibold text-slate-950 hover:bg-emerald-400 disabled:opacity-40 transition shrink-0"
        >
          <span>{{ cloning ? '克隆中...' : '提交克隆' }}</span>
        </button>
      </div>
    </div>

    <!-- Bind Existing Voice ID Form -->
    <div v-else class="space-y-2 text-xs">
      <p class="text-[11px] text-slate-400">
        在百炼控制台上传录音生成音色后，把获得的 <span class="font-mono text-slate-200">voice_id</span> 贴到这里即可直接开播。
      </p>
      <div class="grid grid-cols-2 gap-2">
        <input
          v-model="bindName"
          type="text"
          placeholder="显示名称 (如: 丽丽主号)"
          class="rounded-lg border border-slate-700/80 bg-slate-900/90 px-2.5 py-1.5 text-slate-100 placeholder:text-slate-500 focus:border-violet-500 focus:outline-none"
        />
        <select
          v-model="bindModel"
          class="rounded-lg border border-slate-700/80 bg-slate-900/90 px-2 py-1.5 text-slate-200 focus:border-violet-500 focus:outline-none"
        >
          <option value="cosyvoice-v3-flash">cosyvoice-v3-flash (极速推荐)</option>
          <option value="cosyvoice-v2">cosyvoice-v2</option>
          <option value="cosyvoice-v3-plus">cosyvoice-v3-plus</option>
        </select>
      </div>
      <div class="flex items-center gap-2">
        <input
          v-model="bindVoiceId"
          type="text"
          placeholder="粘贴百炼 voice_id (例如 cosyvoice-v2-xxx-xxx)"
          class="flex-1 rounded-lg border border-slate-700/80 bg-slate-900/90 px-2.5 py-1.5 font-mono text-[11px] text-slate-100 placeholder:text-slate-500 focus:border-violet-500 focus:outline-none"
        />
        <button
          type="button"
          :disabled="!bindName.trim() || !bindVoiceId.trim() || binding"
          @click="submitBind"
          class="inline-flex cursor-pointer items-center gap-1 rounded-lg bg-violet-500 px-3 py-1.5 text-[11px] font-semibold text-white hover:bg-violet-400 disabled:opacity-40 transition shrink-0"
        >
          <Link2 class="h-3.5 w-3.5" />
          <span>{{ binding ? '绑定中...' : '立即绑定' }}</span>
        </button>
      </div>
    </div>

    <!-- Saved Cloned Voices List -->
    <div class="mt-2.5 border-t border-slate-800/80 pt-2">
      <div class="flex items-center justify-between mb-1.5 text-[11px] text-slate-400">
        <span>我的音色库 ({{ clonedVoices.length }})</span>
        <button
          type="button"
          :disabled="syncing"
          @click="handleSyncVoices"
          class="inline-flex cursor-pointer items-center gap-1 rounded border border-slate-700 bg-slate-900 px-2 py-0.5 text-[10px] text-slate-300 hover:bg-slate-800 disabled:opacity-50 transition"
          title="从阿里云百炼控制台同步你创建好的克隆音色"
        >
          <RefreshCw class="h-2.5 w-2.5" :class="syncing ? 'animate-spin' : ''" />
          <span>{{ syncing ? '同步中...' : '同步云端音色' }}</span>
        </button>
      </div>

      <div v-if="!clonedVoices.length" class="rounded-lg border border-dashed border-slate-800 px-3 py-2 text-[11px] text-slate-500">
        暂无克隆音色；录完 10~15 秒后直接填名字点「提交克隆」即可自动上传克隆，无需手动填 URL。
      </div>

      <div v-else class="max-h-28 overflow-y-auto space-y-1.5 pr-0.5">
        <div
          v-for="v in clonedVoices"
          :key="v.id"
          class="flex items-center justify-between gap-2 rounded-lg border px-2.5 py-1.5 text-[11px] transition"
          :class="
            isActiveVoice(v)
              ? 'border-violet-500/50 bg-violet-500/15'
              : 'border-slate-800 bg-slate-900/70'
          "
        >
          <div class="min-w-0 flex-1">
            <div class="flex items-center gap-1.5">
              <span class="font-semibold text-slate-100 truncate">{{ v.name }}</span>
              <span class="rounded bg-slate-800 px-1 py-0.5 font-mono text-[9px] text-slate-400">{{ v.model }}</span>
            </div>
            <p class="truncate font-mono text-[10px] text-slate-500">{{ v.voice_id }}</p>
          </div>

          <div class="flex items-center gap-1 shrink-0">
            <button
              type="button"
              @click="activateVoice(v)"
              class="inline-flex cursor-pointer items-center gap-0.5 rounded px-2 py-1 text-[10px] font-semibold transition"
              :class="
                isActiveVoice(v)
                  ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/30'
                  : 'bg-violet-500 text-white hover:bg-violet-400'
              "
            >
              <Check v-if="isActiveVoice(v)" class="h-2.5 w-2.5" />
              <span>{{ isActiveVoice(v) ? '使用中' : '启用' }}</span>
            </button>
            <button
              type="button"
              :disabled="testingId === v.id"
              @click="handleTestVoice(v)"
              title="试听该音色英文播报效果"
              class="inline-flex cursor-pointer items-center gap-0.5 rounded border border-slate-700 bg-slate-800 px-1.5 py-1 text-[10px] text-slate-200 hover:bg-slate-700 disabled:opacity-50"
            >
              <Play class="h-2.5 w-2.5 fill-current" />
              <span>试听</span>
            </button>
            <button
              type="button"
              @click="emit('delete-voice', v.id)"
              title="删除该音色"
              class="cursor-pointer rounded p-1 text-slate-500 hover:bg-rose-500/15 hover:text-rose-300 transition"
            >
              <Trash2 class="h-3 w-3" />
            </button>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>
