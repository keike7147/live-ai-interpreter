<script setup>
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { AlertCircle, CheckCircle2, X } from 'lucide-vue-next'
import { useStudioSocket } from './composables/useStudioSocket'
import TopStatusBar from './components/TopStatusBar.vue'
import SubtitleStream from './components/SubtitleStream.vue'
import ProductKnowledgePanel from './components/ProductKnowledgePanel.vue'
import VoiceClonePanel from './components/VoiceClonePanel.vue'
import HotkeyPhrasesPanel from './components/HotkeyPhrasesPanel.vue'

const rightTab = ref('voice')

const {
  connected,
  effectiveRunning,
  audioMode,
  setAudioMode,
  loadingSession,
  config,
  apiStatus,
  devices,
  languages,
  clonedVoices,
  currentVoices,
  productKb,
  hotkeys,
  utterances,
  audioLevel,
  toast,
  dismissToast,
  toggleSession,
  updateConfig,
  refreshDevices,
  saveProductKb,
  triggerHotkey,
  updateHotkey,
  replayUtterance,
  clearUtterances,
  sendManualText,
  testAudioOutput,
  cloneVoice,
  bindClonedVoice,
  deleteClonedVoice,
  testClonedVoice,
  syncCloudVoices,
} = useStudioSocket()

function handleGlobalKeydown(e) {
  const keyMap = {
    F1: 0,
    F2: 1,
    F3: 2,
    F4: 3,
    F5: 4,
  }
  if (!(e.key in keyMap)) return

  // Always prevent F1 browser help / F5 page refresh so live broadcast isn't interrupted
  e.preventDefault()

  const activeEl = document.activeElement
  if (activeEl && activeEl.dataset?.hotkeyEditor === 'true') {
    return
  }

  const hk = hotkeys.value[keyMap[e.key]]
  if (hk) {
    triggerHotkey(hk.id)
  }
}

onMounted(() => {
  window.addEventListener('keydown', handleGlobalKeydown)
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', handleGlobalKeydown)
})
</script>

<template>
  <div class="flex h-screen w-screen flex-col overflow-hidden bg-[#090D16] text-slate-100">
    <!-- Top Studio Control Bar -->
    <TopStatusBar
      :connected="connected"
      :running="effectiveRunning"
      :audio-mode="audioMode"
      :loading-session="loadingSession"
      :config="config"
      :api-status="apiStatus"
      :devices="devices"
      :languages="languages"
      :current-voices="currentVoices"
      :audio-level="audioLevel"
      @toggle-session="toggleSession"
      @set-audio-mode="setAudioMode"
      @update-config="updateConfig"
      @refresh-devices="refreshDevices"
      @test-audio-output="testAudioOutput"
    />

    <!-- Main Single-Screen Workspace -->
    <main class="flex-1 min-h-0 p-3.5 grid grid-cols-1 lg:grid-cols-12 gap-3.5">
      <!-- Left: Real-time Subtitle & Latency Stream -->
      <div class="lg:col-span-7 xl:col-span-8 min-h-0">
        <SubtitleStream
          :utterances="utterances"
          :config="config"
          :audio-level="audioLevel"
          @replay="replayUtterance"
          @clear="clearUtterances"
          @send-manual="sendManualText"
          @update-config="updateConfig"
        />
      </div>

      <!-- Right: Voice Clone / Product Knowledge + F1~F5 Hotkeys -->
      <div class="lg:col-span-5 xl:col-span-4 flex flex-col gap-3 min-h-0">
        <div class="grid grid-cols-2 gap-1.5 rounded-xl border border-slate-800/90 bg-[#0D1322]/90 p-1 text-xs shrink-0">
          <button
            type="button"
            @click="rightTab = 'voice'"
            class="cursor-pointer rounded-lg py-1.5 font-medium transition"
            :class="
              rightTab === 'voice'
                ? 'bg-violet-500/20 text-violet-200 border border-violet-500/30'
                : 'text-slate-400 hover:text-slate-200'
            "
          >
            🎙️ 本人音色克隆
          </button>
          <button
            type="button"
            @click="rightTab = 'kb'"
            class="cursor-pointer rounded-lg py-1.5 font-medium transition"
            :class="
              rightTab === 'kb'
                ? 'bg-indigo-500/20 text-indigo-200 border border-indigo-500/30'
                : 'text-slate-400 hover:text-slate-200'
            "
          >
            📦 专业术语词库
          </button>
        </div>

        <VoiceClonePanel
          v-if="rightTab === 'voice'"
          :api-status="apiStatus"
          :config="config"
          :cloned-voices="clonedVoices"
          @clone-voice="cloneVoice"
          @bind-voice="bindClonedVoice"
          @delete-voice="deleteClonedVoice"
          @test-voice="testClonedVoice"
          @sync-voices="syncCloudVoices"
          @update-config="updateConfig"
        />
        <ProductKnowledgePanel
          v-else
          :product-kb="productKb"
          @save="saveProductKb"
        />
        <HotkeyPhrasesPanel
          :hotkeys="hotkeys"
          :target-lang="config.target_lang"
          @trigger="triggerHotkey"
          @update-hotkey="updateHotkey"
        />
      </div>
    </main>

    <!-- Floating Toast Notification -->
    <div
      v-if="toast"
      class="fixed bottom-4 right-4 z-50 flex max-w-md items-start gap-2.5 rounded-xl border px-4 py-3 text-xs shadow-2xl backdrop-blur-md"
      :class="
        toast.type === 'success'
          ? 'border-emerald-500/40 bg-emerald-950/90 text-emerald-100'
          : 'border-rose-500/40 bg-rose-950/90 text-rose-100'
      "
    >
      <CheckCircle2 v-if="toast.type === 'success'" class="h-4 w-4 shrink-0 text-emerald-400 mt-0.5" />
      <AlertCircle v-else class="h-4 w-4 shrink-0 text-rose-400 mt-0.5" />
      <p class="leading-relaxed">{{ toast.message }}</p>
      <button
        type="button"
        @click="dismissToast"
        class="ml-2 cursor-pointer text-slate-400 hover:text-white"
      >
        <X class="h-3.5 w-3.5" />
      </button>
    </div>
  </div>
</template>
