function base64ToUint8Array(b64) {
  const binary = atob(b64)
  const len = binary.length
  const bytes = new Uint8Array(len)
  for (let i = 0; i < len; i += 1) {
    bytes[i] = binary.charCodeAt(i)
  }
  return bytes
}

function downsampleAndEncodeWav16k(floatChunks, srcRate) {
  let totalLen = 0
  for (const c of floatChunks) totalLen += c.length
  const merged = new Float32Array(totalLen)
  let offset = 0
  for (const c of floatChunks) {
    merged.set(c, offset)
    offset += c.length
  }

  const dstRate = 16000
  let resampled = merged
  if (srcRate !== dstRate && merged.length > 0) {
    const newLen = Math.max(1, Math.round((merged.length * dstRate) / srcRate))
    resampled = new Float32Array(newLen)
    const ratio = (merged.length - 1) / Math.max(1, newLen - 1)
    for (let i = 0; i < newLen; i += 1) {
      const idx = i * ratio
      const lo = Math.floor(idx)
      const hi = Math.min(merged.length - 1, lo + 1)
      const frac = idx - lo
      resampled[i] = merged[lo] * (1 - frac) + merged[hi] * frac
    }
  }

  const dataBytes = resampled.length * 2
  const buffer = new ArrayBuffer(44 + dataBytes)
  const view = new DataView(buffer)

  const writeStr = (pos, s) => {
    for (let i = 0; i < s.length; i += 1) view.setUint8(pos + i, s.charCodeAt(i))
  }
  writeStr(0, 'RIFF')
  view.setUint32(4, 36 + dataBytes, true)
  writeStr(8, 'WAVE')
  writeStr(12, 'fmt ')
  view.setUint32(16, 16, true) // PCM header size
  view.setUint16(20, 1, true) // PCM format
  view.setUint16(22, 1, true) // mono
  view.setUint32(24, dstRate, true)
  view.setUint32(28, dstRate * 2, true)
  view.setUint16(32, 2, true)
  view.setUint16(34, 16, true)
  writeStr(36, 'data')
  view.setUint32(40, dataBytes, true)

  let ptr = 44
  for (let i = 0; i < resampled.length; i += 1) {
    const s = Math.max(-1, Math.min(1, resampled[i]))
    view.setInt16(ptr, s < 0 ? s * 0x8000 : s * 0x7fff, true)
    ptr += 2
  }
  return new Uint8Array(buffer)
}

export function useBrowserAudio() {
  let audioCtx = null
  let nextPlayTime = 0
  let playbackUntil = 0
  let oddByteCarry = null

  let micStream = null
  let micSource = null
  let processorNode = null
  let muteGain = null
  let isCapturing = false

  // VAD state
  let preRoll = []
  let speechFrames = []
  let inSpeech = false
  let speechSamples = 0
  let silenceSamples = 0
  let lastLevelEmit = 0

  async function ensureAudioContext() {
    const Ctx = window.AudioContext || window.webkitAudioContext
    if (!Ctx) {
      throw new Error('当前浏览器不支持 Web Audio API，请换用 Chrome / Safari / Edge 浏览器。')
    }
    if (!audioCtx || audioCtx.state === 'closed') {
      audioCtx = new Ctx()
      nextPlayTime = 0
      playbackUntil = 0
    }
    if (audioCtx.state === 'suspended') {
      await audioCtx.resume()
    }
    return audioCtx
  }

  async function unlockAudio() {
    try {
      await ensureAudioContext()
    } catch {
      // Ignore unlock failures when not triggered by a gesture
    }
  }

  function resetVadState() {
    preRoll = []
    speechFrames = []
    inSpeech = false
    speechSamples = 0
    silenceSamples = 0
  }

  async function playTestChime() {
    const ctx = await ensureAudioContext()
    const sr = ctx.sampleRate
    const duration = 0.42
    const totalFrames = Math.floor(sr * duration)
    const buf = ctx.createBuffer(1, totalFrames, sr)
    const ch = buf.getChannelData(0)
    const half = Math.floor(totalFrames / 2)
    for (let i = 0; i < totalFrames; i += 1) {
      const freq = i < half ? 523.25 : 783.99
      ch[i] = 0.22 * Math.sin((2 * Math.PI * freq * i) / sr)
    }
    const fade = Math.min(400, Math.floor(totalFrames / 8))
    for (let i = 0; i < fade; i += 1) {
      ch[i] *= i / fade
      ch[totalFrames - 1 - i] *= i / fade
    }
    const src = ctx.createBufferSource()
    src.buffer = buf
    src.connect(ctx.destination)
    const startAt = Math.max(ctx.currentTime + 0.02, nextPlayTime)
    src.start(startAt)
    nextPlayTime = startAt + buf.duration
    playbackUntil = nextPlayTime
  }

  async function playPcm24kBase64(pcmB64, sampleRate = 24000) {
    if (!pcmB64) return
    const ctx = await ensureAudioContext()
    let bytes = base64ToUint8Array(pcmB64)
    if (oddByteCarry !== null) {
      const merged = new Uint8Array(bytes.length + 1)
      merged[0] = oddByteCarry
      merged.set(bytes, 1)
      bytes = merged
      oddByteCarry = null
    }
    const evenLen = bytes.length - (bytes.length % 2)
    if (bytes.length % 2 === 1) {
      oddByteCarry = bytes[bytes.length - 1]
    }
    if (evenLen <= 0) return

    const sampleCount = evenLen / 2
    const buf = ctx.createBuffer(1, sampleCount, sampleRate)
    const ch = buf.getChannelData(0)
    const view = new DataView(bytes.buffer, bytes.byteOffset, evenLen)
    for (let i = 0; i < sampleCount; i += 1) {
      ch[i] = view.getInt16(i * 2, true) / 32768.0
    }

    const src = ctx.createBufferSource()
    src.buffer = buf
    src.connect(ctx.destination)
    const startAt = Math.max(ctx.currentTime + 0.025, nextPlayTime)
    src.start(startAt)
    nextPlayTime = startAt + buf.duration
    playbackUntil = nextPlayTime
  }

  async function playEncodedAudioBase64(audioB64) {
    if (!audioB64) return
    const ctx = await ensureAudioContext()
    const bytes = base64ToUint8Array(audioB64)
    const copyBuf = bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength)
    const audioBuf = await ctx.decodeAudioData(copyBuf)
    const src = ctx.createBufferSource()
    src.buffer = audioBuf
    src.connect(ctx.destination)
    const startAt = Math.max(ctx.currentTime + 0.025, nextPlayTime)
    src.start(startAt)
    nextPlayTime = startAt + audioBuf.duration
    playbackUntil = nextPlayTime
  }

  async function startMic({ config, onLevel, onSegment, onError }) {
    stopMic(onLevel)
    const ctx = await ensureAudioContext()
    if (!navigator.mediaDevices?.getUserMedia) {
      throw new Error('当前页面非 HTTPS 或浏览器不支持麦克风权限，无法开启浏览器收音。')
    }

    try {
      micStream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
          channelCount: 1,
        },
      })
    } catch (err) {
      throw new Error(`无法获取麦克风权限：${err?.message || err}`)
    }

    const srcSr = ctx.sampleRate
    resetVadState()
    isCapturing = true

    micSource = ctx.createMediaStreamSource(micStream)
    processorNode = ctx.createScriptProcessor(2048, 1, 1)
    muteGain = ctx.createGain()
    muteGain.gain.value = 0

    const flushSegment = () => {
      if (!speechFrames.length) {
        resetVadState()
        return
      }
      const minSamples = Math.floor(srcSr * (config.vad_min_speech_duration || 0.35))
      if (speechSamples >= minSamples) {
        const wavBytes = downsampleAndEncodeWav16k(speechFrames, srcSr)
        try {
          onSegment?.(wavBytes)
        } catch (err) {
          onError?.(err?.message || String(err))
        }
      }
      resetVadState()
    }

    processorNode.onaudioprocess = (event) => {
      if (!isCapturing) return
      const input = event.inputBuffer.getChannelData(0)
      const chunk = new Float32Array(input.length)
      chunk.set(input)

      let sumSq = 0
      for (let i = 0; i < chunk.length; i += 1) {
        sumSq += chunk[i] * chunk[i]
      }
      const rms = Math.sqrt(sumSq / Math.max(1, chunk.length))
      const suppressed = Boolean(config.echo_guard && ctx.currentTime < playbackUntil + 0.18)

      if (suppressed) {
        if (inSpeech || speechFrames.length) resetVadState()
      } else {
        const threshold = config.vad_energy_threshold || 0.015
        if (rms >= threshold) {
          if (!inSpeech) {
            inSpeech = true
            if (preRoll.length) {
              for (const p of preRoll) {
                speechFrames.push(p)
                speechSamples += p.length
              }
              preRoll = []
            }
          }
          speechFrames.push(chunk)
          speechSamples += chunk.length
          silenceSamples = 0
          const maxSamples = Math.floor(srcSr * (config.vad_max_speech_duration || 8.0))
          if (speechSamples >= maxSamples) flushSegment()
        } else if (inSpeech) {
          speechFrames.push(chunk)
          speechSamples += chunk.length
          silenceSamples += chunk.length
          const silenceLimit = Math.floor(srcSr * (config.vad_silence_duration || 0.18))
          const breathSpeechMin = Math.floor(srcSr * 1.4)
          const breathSilenceLimit = Math.floor(srcSr * 0.12)
          if (
            silenceSamples >= silenceLimit ||
            (speechSamples >= breathSpeechMin && silenceSamples >= breathSilenceLimit)
          ) {
            flushSegment()
          }
        } else {
          preRoll.push(chunk)
          if (preRoll.length > 8) preRoll.shift()
        }
      }

      const now = performance.now()
      if (onLevel && now - lastLevelEmit >= 65) {
        lastLevelEmit = now
        onLevel({
          rms: Number(rms.toFixed(5)),
          is_speaking: inSpeech && !suppressed,
          threshold: config.vad_energy_threshold || 0.015,
          suppressed,
        })
      }
    }

    micSource.connect(processorNode)
    processorNode.connect(muteGain)
    muteGain.connect(ctx.destination)
  }

  function stopMic(onLevel) {
    isCapturing = false
    if (processorNode) {
      try {
        processorNode.disconnect()
      } catch {}
      processorNode.onaudioprocess = null
      processorNode = null
    }
    if (micSource) {
      try {
        micSource.disconnect()
      } catch {}
      micSource = null
    }
    if (muteGain) {
      try {
        muteGain.disconnect()
      } catch {}
      muteGain = null
    }
    if (micStream) {
      micStream.getTracks().forEach((t) => t.stop())
      micStream = null
    }
    resetVadState()
    if (onLevel) {
      onLevel({ rms: 0, is_speaking: false, threshold: 0.015, suppressed: false })
    }
  }

  return {
    unlockAudio,
    playTestChime,
    playPcm24kBase64,
    playEncodedAudioBase64,
    startMic,
    stopMic,
  }
}
