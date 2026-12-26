import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { useBrowserAudio } from './useBrowserAudio'

export function useStudioSocket() {
  const connected = ref(false)
  const running = ref(false)
  const browserRunning = ref(false)
  const loadingSession = ref(false)

  const isLocalHost = ['localhost', '127.0.0.1', '::1'].includes(window.location.hostname)
  const audioMode = ref(isLocalHost ? 'local' : 'browser')
  const clientId =
    typeof crypto !== 'undefined' && crypto.randomUUID
      ? crypto.randomUUID()
      : `${Math.random().toString(36).slice(2)}${Date.now().toString(36)}`
  const browserAudio = useBrowserAudio()
  const effectiveRunning = computed(() =>
    audioMode.value === 'browser' ? browserRunning.value : running.value
  )

  const config = reactive({
    target_lang: 'en',
    translation_mode: 'native',
    voice: 'en-US-JennyNeural',
    tts_engine: 'local',
    tts_rate: '+5%',
    cloned_voice_id: null,
    input_device_id: null,
    output_device_id: null,
    vad_energy_threshold: 0.015,
    vad_silence_duration: 0.18,
    vad_min_speech_duration: 0.35,
    vad_max_speech_duration: 8.0,
    audio_sample_rate: 16000,
    echo_guard: true,
  })

  const apiStatus = reactive({
    asr_provider: 'local',
    asr_label: '本地离线 SenseVoice',
    local_asr_ready: false,
    local_tts_ready: false,
    groq_configured: false,
    deepseek_configured: false,
    dashscope_configured: false,
    cosyvoice_model: 'cosyvoice-v2',
    ready: false,
    missing_keys: [],
    env_path: '',
  })

  const devices = reactive({
    inputs: [],
    outputs: [],
    default_input_id: null,
    default_output_id: null,
  })

  const languages = ref([])
  const voicesByLang = ref({})
  const clonedVoices = ref([])
  const cosyvoicePresets = ref([])
  const productKb = reactive({
    product_name: '',
    price_promo: '',
    selling_points: '',
    extra_notes: '',
  })
  const hotkeys = ref([])
  const utterances = ref([])

  const audioLevel = reactive({
    rms: 0,
    is_speaking: false,
    threshold: 0.015,
    suppressed: false,
  })

  const toast = ref(null)
  let toastTimer = null
  let ws = null
  let reconnectTimer = null
  let pingTimer = null
  let reconnectAttempts = 0

  function showToast(message, type = 'error') {
    toast.value = { message, type }
    if (toastTimer) clearTimeout(toastTimer)
    toastTimer = setTimeout(() => {
      toast.value = null
    }, 6000)
  }

  function dismissToast() {
    toast.value = null
    if (toastTimer) clearTimeout(toastTimer)
  }

  function applySnapshot(data) {
    if (typeof data.running === 'boolean') running.value = data.running
    if (data.config) Object.assign(config, data.config)
    if (data.api_status) Object.assign(apiStatus, data.api_status)
    if (data.devices) Object.assign(devices, data.devices)
    if (Array.isArray(data.languages)) languages.value = data.languages
    if (data.voices_by_lang) voicesByLang.value = data.voices_by_lang
    if (Array.isArray(data.cloned_voices)) clonedVoices.value = data.cloned_voices
    if (Array.isArray(data.cosyvoice_presets)) cosyvoicePresets.value = data.cosyvoice_presets
    if (data.product_kb) Object.assign(productKb, data.product_kb)
    if (Array.isArray(data.hotkeys)) hotkeys.value = data.hotkeys
    if (Array.isArray(data.utterances)) utterances.value = data.utterances
  }

  function upsertUtterance(record) {
    const idx = utterances.value.findIndex((u) => u.id === record.id)
    if (idx === -1) {
      utterances.value.push(record)
      if (utterances.value.length > 100) utterances.value.shift()
    } else {
      utterances.value[idx] = record
    }
  }

  function handleWsMessage(raw) {
    if (raw === 'pong') return
    let msg
    try {
      msg = JSON.parse(raw)
    } catch {
      return
    }

    switch (msg.type) {
      case 'init_state':
        applySnapshot(msg)
        break
      case 'status_changed':
        running.value = Boolean(msg.running)
        if (!running.value) {
          audioLevel.rms = 0
          audioLevel.is_speaking = false
          audioLevel.suppressed = false
        }
        break
      case 'config_updated':
        if (msg.config) Object.assign(config, msg.config)
        break
      case 'devices_updated':
        if (msg.devices) Object.assign(devices, msg.devices)
        break
      case 'product_kb_updated':
        if (msg.product_kb) Object.assign(productKb, msg.product_kb)
        break
      case 'hotkeys_updated':
        if (Array.isArray(msg.hotkeys)) hotkeys.value = msg.hotkeys
        break
      case 'cloned_voices_updated':
        if (Array.isArray(msg.cloned_voices)) clonedVoices.value = msg.cloned_voices
        break
      case 'audio_level':
        if (audioMode.value === 'local') {
          audioLevel.rms = msg.rms ?? 0
          audioLevel.is_speaking = Boolean(msg.is_speaking)
          audioLevel.threshold = msg.threshold ?? config.vad_energy_threshold
          audioLevel.suppressed = Boolean(msg.suppressed)
        }
        break
      case 'remote_audio_chunk':
        if (audioMode.value === 'browser') {
          browserAudio.playPcm24kBase64(msg.pcm_b64, msg.sr || 24000).catch(() => {})
        }
        break
      case 'remote_audio_file':
        if (audioMode.value === 'browser') {
          browserAudio.playEncodedAudioBase64(msg.audio_b64).catch(() => {})
        }
        break
      case 'utterance_created':
      case 'utterance_updated':
        if (msg.utterance) upsertUtterance(msg.utterance)
        break
      case 'utterance_delta': {
        const target = utterances.value.find((u) => u.id === msg.id)
        if (target) {
          target.translated_text = msg.translated_text
        }
        break
      }
      case 'utterance_discarded':
        utterances.value = utterances.value.filter((u) => u.id !== msg.id)
        break
      case 'utterances_cleared':
        utterances.value = []
        break
      case 'error':
        if (msg.message) showToast(msg.message, 'error')
        break
    }
  }

  function connectWs() {
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    const wsUrl = `${protocol}//${window.location.host}/ws?client_id=${encodeURIComponent(clientId)}`
    ws = new WebSocket(wsUrl)

    ws.onopen = () => {
      connected.value = true
      reconnectAttempts = 0
      if (pingTimer) clearInterval(pingTimer)
      pingTimer = setInterval(() => {
        if (ws && ws.readyState === WebSocket.OPEN) {
          ws.send('ping')
        }
      }, 20000)
    }

    ws.onmessage = (evt) => handleWsMessage(evt.data)

    ws.onclose = () => {
      connected.value = false
      if (pingTimer) clearInterval(pingTimer)
      const delay = Math.min(5000, 800 * Math.pow(1.5, reconnectAttempts++))
      reconnectTimer = setTimeout(connectWs, delay)
    }

    ws.onerror = () => {
      ws?.close()
    }
  }

  async function apiFetch(path, options = {}) {
    const headers = { 'Content-Type': 'application/json', ...(options.headers || {}) }
    if (audioMode.value === 'browser') {
      headers['X-Remote-Client-Id'] = clientId
    }
    const res = await fetch(path, {
      ...options,
      headers,
    })
    const data = await res.json().catch(() => ({}))
    if (!res.ok) {
      const detail = data.detail || `请求失败 (${res.status})`
      showToast(detail, 'error')
      throw new Error(detail)
    }
    return data
  }

  function _updateLocalLevel(lvl) {
    audioLevel.rms = lvl.rms ?? 0
    audioLevel.is_speaking = Boolean(lvl.is_speaking)
    audioLevel.threshold = lvl.threshold ?? config.vad_energy_threshold
    audioLevel.suppressed = Boolean(lvl.suppressed)
  }

  async function _uploadRemoteSegment(wavBytes) {
    const res = await fetch('/api/remote/segment', {
      method: 'POST',
      headers: {
        'Content-Type': 'audio/wav',
        'X-Remote-Client-Id': clientId,
      },
      body: wavBytes,
    })
    if (!res.ok) {
      const data = await res.json().catch(() => ({}))
      showToast(data.detail || `上传语音片段失败 (${res.status})`, 'error')
    }
  }

  async function setAudioMode(mode) {
    if (mode !== 'local' && mode !== 'browser') return
    if (mode === audioMode.value) return
    if (browserRunning.value) {
      browserAudio.stopMic(_updateLocalLevel)
      browserRunning.value = false
    }
    if (running.value && mode === 'browser') {
      await apiFetch('/api/session/stop', { method: 'POST' }).catch(() => {})
    }
    audioMode.value = mode
    if (mode === 'browser') {
      await browserAudio.unlockAudio()
      showToast('已切换至远程浏览器模式：将使用你当前设备的麦克风与耳机/直播线', 'success')
    } else {
      showToast('已切换至主机声卡模式', 'success')
    }
  }

  async function toggleSession() {
    if (loadingSession.value) return
    loadingSession.value = true
    try {
      if (audioMode.value === 'browser') {
        if (browserRunning.value) {
          browserAudio.stopMic(_updateLocalLevel)
          browserRunning.value = false
        } else {
          await browserAudio.startMic({
            config,
            onLevel: _updateLocalLevel,
            onSegment: (wavBytes) => {
              _uploadRemoteSegment(wavBytes).catch(() => {})
            },
            onError: (msg) => showToast(msg, 'error'),
          })
          browserRunning.value = true
        }
        return
      }

      if (running.value) {
        await apiFetch('/api/session/stop', { method: 'POST' })
      } else {
        const res = await apiFetch('/api/session/start', { method: 'POST' })
        if (res.api_status) Object.assign(apiStatus, res.api_status)
      }
    } catch (err) {
      showToast(err?.message || '开启同传失败', 'error')
    } finally {
      loadingSession.value = false
    }
  }

  async function updateConfig(patch) {
    const updated = await apiFetch('/api/config', {
      method: 'POST',
      body: JSON.stringify(patch),
    })
    Object.assign(config, updated)
  }

  async function refreshDevices() {
    const data = await apiFetch('/api/devices/refresh', { method: 'POST' })
    Object.assign(devices, data)
    showToast('音频设备列表已刷新', 'success')
  }

  async function saveProductKb(payload) {
    const data = await apiFetch('/api/product-kb', {
      method: 'POST',
      body: JSON.stringify(payload),
    })
    Object.assign(productKb, data)
    showToast('商品知识库已同步至 DeepSeek 翻译上下文', 'success')
  }

  async function triggerHotkey(hotkeyId) {
    if (audioMode.value === 'browser') await browserAudio.unlockAudio()
    return apiFetch(`/api/hotkeys/${hotkeyId}/trigger`, {
      method: 'POST',
      body: JSON.stringify({}),
    })
  }

  async function updateHotkey(hotkeyId, payload) {
    return apiFetch(`/api/hotkeys/${hotkeyId}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    })
  }

  async function replayUtterance(utteranceId) {
    if (audioMode.value === 'browser') await browserAudio.unlockAudio()
    return apiFetch(`/api/utterances/${utteranceId}/replay`, { method: 'POST' })
  }

  async function clearUtterances() {
    return apiFetch('/api/utterances/clear', { method: 'POST' })
  }

  async function sendManualText(text) {
    if (audioMode.value === 'browser') await browserAudio.unlockAudio()
    return apiFetch('/api/test/translate', {
      method: 'POST',
      body: JSON.stringify({ text }),
    })
  }

  async function testAudioOutput() {
    if (audioMode.value === 'browser') {
      await browserAudio.playTestChime()
      showToast('已在当前浏览器耳机/直播线通道播放测试提示音', 'success')
      return
    }
    const res = await apiFetch('/api/test/audio-output', {
      method: 'POST',
      body: JSON.stringify({ output_device_id: config.output_device_id }),
    })
    showToast(`测试音已输出至: ${res.device_name}`, 'success')
  }

  async function cloneVoice(formData) {
    const res = await fetch('/api/voices/clone', {
      method: 'POST',
      body: formData,
    })
    const data = await res.json().catch(() => ({}))
    if (!res.ok) {
      const detail = data.detail || `克隆失败 (${res.status})`
      showToast(detail, 'error')
      throw new Error(detail)
    }
    if (Array.isArray(data.cloned_voices)) clonedVoices.value = data.cloned_voices
    showToast(`音色「${data.voice?.name || ''}」克隆成功`, 'success')
    return data
  }

  async function bindClonedVoice(payload) {
    const data = await apiFetch('/api/voices/bind', {
      method: 'POST',
      body: JSON.stringify(payload),
    })
    if (Array.isArray(data.cloned_voices)) clonedVoices.value = data.cloned_voices
    showToast(`已绑定百炼音色「${data.voice?.name || ''}」`, 'success')
    return data
  }

  async function deleteClonedVoice(itemId) {
    const data = await apiFetch(`/api/voices/${encodeURIComponent(itemId)}`, {
      method: 'DELETE',
    })
    if (Array.isArray(data.cloned_voices)) clonedVoices.value = data.cloned_voices
    showToast('已删除该克隆音色', 'success')
    return data
  }

  async function testClonedVoice(payload) {
    if (audioMode.value === 'browser') await browserAudio.unlockAudio()
    const data = await apiFetch('/api/voices/test', {
      method: 'POST',
      body: JSON.stringify(payload),
    })
    showToast(
      audioMode.value === 'browser' ? '试听语音已发送至你当前设备播放' : '百炼试听语音已发送至输出声卡',
      'success'
    )
    return data
  }

  async function syncCloudVoices() {
    const data = await apiFetch('/api/voices/sync', { method: 'POST' })
    if (Array.isArray(data.cloned_voices)) clonedVoices.value = data.cloned_voices
    showToast(`云端音色同步完成，当前共 ${clonedVoices.value.length} 个克隆音色`, 'success')
    return data
  }

  const currentVoices = computed(() => {
    if (config.tts_engine === 'cosyvoice') {
      const cloned = clonedVoices.value.map((v) => ({
        id: v.voice_id,
        name: `${v.name} (本人克隆)`,
        gender: 'clone',
        badge: '🎙️',
      }))
      const presets = cosyvoicePresets.value.map((p) => ({
        ...p,
        badge: p.gender === 'female' ? '♀' : '♂',
      }))
      return [...cloned, ...presets]
    }
    return (voicesByLang.value[config.target_lang] || []).map((v) => ({
      ...v,
      badge: v.gender === 'female' ? '♀' : '♂',
    }))
  })

  onMounted(() => {
    connectWs()
  })

  onBeforeUnmount(() => {
    browserAudio.stopMic()
    if (reconnectTimer) clearTimeout(reconnectTimer)
    if (pingTimer) clearInterval(pingTimer)
    if (toastTimer) clearTimeout(toastTimer)
    ws?.close()
  })

  return {
    connected,
    running,
    effectiveRunning,
    audioMode,
    setAudioMode,
    loadingSession,
    config,
    apiStatus,
    devices,
    languages,
    voicesByLang,
    clonedVoices,
    cosyvoicePresets,
    currentVoices,
    productKb,
    hotkeys,
    utterances,
    audioLevel,
    toast,
    dismissToast,
    showToast,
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
  }
}
