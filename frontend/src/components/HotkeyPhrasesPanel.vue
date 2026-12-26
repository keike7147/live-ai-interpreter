<script setup>
import { ref } from 'vue'
import { Zap, Pencil, Check, X, Volume2 } from 'lucide-vue-next'

const props = defineProps({
  hotkeys: { type: Array, required: true },
  targetLang: { type: String, required: true },
})

const emit = defineEmits(['trigger', 'update-hotkey'])

const editingId = ref(null)
const editText = ref('')
const activeId = ref(null)

function getScript(hotkey) {
  return hotkey.scripts?.[props.targetLang] || hotkey.scripts?.en || ''
}

function startEdit(hotkey) {
  editingId.value = hotkey.id
  editText.value = getScript(hotkey)
}

function cancelEdit() {
  editingId.value = null
  editText.value = ''
}

async function saveEdit(hotkey) {
  await emit('update-hotkey', hotkey.id, {
    lang: props.targetLang,
    text: editText.value,
  })
  editingId.value = null
}

async function handleTrigger(hotkey) {
  activeId.value = hotkey.id
  try {
    await emit('trigger', hotkey.id)
  } finally {
    setTimeout(() => {
      if (activeId.value === hotkey.id) activeId.value = null
    }, 600)
  }
}
</script>

<template>
  <section class="flex flex-1 min-h-0 flex-col rounded-2xl border border-slate-800/90 bg-[#0D1322]/90 p-3.5 shadow-xl">
    <div class="flex items-center justify-between gap-2 mb-2.5">
      <div class="flex items-center gap-2">
        <Zap class="h-4 w-4 text-amber-400" />
        <h2 class="text-sm font-semibold text-slate-100">一键促单快捷话术</h2>
      </div>
      <span class="text-[11px] text-slate-400">F1~F5 直出 TTS · 跳过翻译</span>
    </div>

    <div class="flex-1 min-h-0 overflow-y-auto space-y-2 pr-0.5">
      <div
        v-for="hk in hotkeys"
        :key="hk.id"
        class="group rounded-xl border border-slate-800/90 bg-[#121A2D]/85 p-2.5 transition hover:border-amber-500/40"
        :class="activeId === hk.id ? 'border-amber-400 bg-amber-500/10' : ''"
      >
        <div class="flex items-center justify-between gap-2">
          <button
            type="button"
            @click="handleTrigger(hk)"
            class="flex flex-1 cursor-pointer items-center gap-2.5 text-left min-w-0"
          >
            <span
              class="inline-flex h-6 min-w-[2.1rem] shrink-0 items-center justify-center rounded-md border border-amber-500/35 bg-amber-500/15 px-1.5 font-mono text-[11px] font-bold text-amber-300"
            >
              {{ hk.key }}
            </span>
            <div class="min-w-0 flex-1">
              <div class="flex items-center gap-1.5">
                <span class="text-xs font-semibold text-slate-100 truncate">{{ hk.label }}</span>
                <span class="text-[10px] text-slate-500 truncate hidden sm:inline">{{ hk.description }}</span>
              </div>
            </div>
          </button>

          <div class="flex items-center gap-1 shrink-0">
            <button
              v-if="editingId !== hk.id"
              type="button"
              @click.stop="startEdit(hk)"
              title="编辑当前语种播报脚本"
              class="cursor-pointer rounded-md p-1 text-slate-500 hover:bg-slate-800 hover:text-slate-200 transition"
            >
              <Pencil class="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              @click="handleTrigger(hk)"
              title="立即外语语音播报"
              class="inline-flex cursor-pointer items-center gap-1 rounded-lg bg-amber-500/90 px-2.5 py-1 text-[11px] font-semibold text-slate-950 hover:bg-amber-400 transition"
            >
              <Volume2 class="h-3 w-3" />
              <span>播报</span>
            </button>
          </div>
        </div>

        <div v-if="editingId === hk.id" class="mt-2 space-y-1.5">
          <textarea
            v-model="editText"
            rows="2"
            data-hotkey-editor="true"
            class="w-full resize-none rounded-lg border border-amber-500/40 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100 focus:outline-none"
          ></textarea>
          <div class="flex justify-end gap-1.5">
            <button
              type="button"
              @click="cancelEdit"
              class="inline-flex cursor-pointer items-center gap-1 rounded-md border border-slate-700 bg-slate-800 px-2 py-1 text-[11px] text-slate-300 hover:bg-slate-700"
            >
              <X class="h-3 w-3" /> 取消
            </button>
            <button
              type="button"
              @click="saveEdit(hk)"
              class="inline-flex cursor-pointer items-center gap-1 rounded-md bg-emerald-500 px-2 py-1 text-[11px] font-semibold text-slate-950 hover:bg-emerald-400"
            >
              <Check class="h-3 w-3" /> 保存
            </button>
          </div>
        </div>
        <p v-else class="mt-1.5 line-clamp-2 text-[11px] leading-relaxed text-slate-400">
          {{ getScript(hk) }}
        </p>
      </div>
    </div>
  </section>
</template>
