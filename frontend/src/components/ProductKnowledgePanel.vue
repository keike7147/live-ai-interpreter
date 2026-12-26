<script setup>
import { computed, reactive, watch } from 'vue'
import { PackageCheck, Save, Check } from 'lucide-vue-next'

const props = defineProps({
  productKb: { type: Object, required: true },
})

const emit = defineEmits(['save'])

const form = reactive({
  product_name: '',
  price_promo: '',
  selling_points: '',
  extra_notes: '',
})

watch(
  () => ({ ...props.productKb }),
  (val) => {
    form.product_name = val.product_name || ''
    form.price_promo = val.price_promo || ''
    form.selling_points = val.selling_points || ''
    form.extra_notes = val.extra_notes || ''
  },
  { immediate: true, deep: true }
)

const isDirty = computed(() => {
  return (
    form.product_name !== (props.productKb.product_name || '') ||
    form.price_promo !== (props.productKb.price_promo || '') ||
    form.selling_points !== (props.productKb.selling_points || '') ||
    form.extra_notes !== (props.productKb.extra_notes || '')
  )
})

function handleSave() {
  emit('save', { ...form })
}
</script>

<template>
  <section class="rounded-2xl border border-slate-800/90 bg-[#0D1322]/90 p-3.5 shadow-xl">
    <div class="flex items-center justify-between gap-2 mb-2.5">
      <div class="flex items-center gap-2">
        <PackageCheck class="h-4 w-4 text-indigo-400" />
        <h2 class="text-sm font-semibold text-slate-100">专业术语 / 商品词库（可选）</h2>
      </div>
      <span
        class="inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[11px] font-medium"
        :class="
          isDirty
            ? 'bg-amber-500/15 text-amber-300 border border-amber-500/30'
            : 'bg-emerald-500/10 text-emerald-300 border border-emerald-500/20'
        "
      >
        <Check v-if="!isDirty" class="h-3 w-3" />
        {{ isDirty ? '未同步' : '已同步' }}
      </span>
    </div>
    <p class="mb-2 text-[11px] text-slate-400">
      留空即纯原话同传；填写后仅在你口播提到相关词时纠错，绝不会主动插广告。
    </p>

    <div class="space-y-2 text-xs">
      <div class="grid grid-cols-1 gap-2">
        <div>
          <label class="mb-1 block text-[11px] text-slate-400">主题 / 商品名称（可选）</label>
          <input
            v-model="form.product_name"
            type="text"
            placeholder="留空即可；需要固定英文译名时再填写"
            class="w-full rounded-lg border border-slate-700/80 bg-slate-900/90 px-2.5 py-1.5 text-slate-100 placeholder:text-slate-500 focus:border-indigo-500 focus:outline-none"
          />
        </div>

        <div>
          <label class="mb-1 block text-[11px] text-slate-400">关键数字 / 价格备忘（可选）</label>
          <input
            v-model="form.price_promo"
            type="text"
            placeholder="例如：出现专有名词或特定币种时用于纠偏"
            class="w-full rounded-lg border border-slate-700/80 bg-slate-900/90 px-2.5 py-1.5 text-slate-100 placeholder:text-slate-500 focus:border-indigo-500 focus:outline-none"
          />
        </div>

        <div>
          <label class="mb-1 block text-[11px] text-slate-400">专有术语对照（可选）</label>
          <textarea
            v-model="form.selling_points"
            rows="2"
            placeholder="例如：品牌名、行业黑话固定译法..."
            class="w-full resize-none rounded-lg border border-slate-700/80 bg-slate-900/90 px-2.5 py-1.5 text-slate-100 placeholder:text-slate-500 focus:border-indigo-500 focus:outline-none"
          ></textarea>
        </div>

        <div class="flex items-end gap-2">
          <div class="flex-1">
            <label class="mb-1 block text-[11px] text-slate-400">话术风格补充</label>
            <input
              v-model="form.extra_notes"
              type="text"
              placeholder="例如：语气热情有感染力、短句口语化"
              class="w-full rounded-lg border border-slate-700/80 bg-slate-900/90 px-2.5 py-1.5 text-slate-100 placeholder:text-slate-500 focus:border-indigo-500 focus:outline-none"
            />
          </div>
          <button
            type="button"
            @click="handleSave"
            class="inline-flex cursor-pointer items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition shrink-0"
            :class="
              isDirty
                ? 'bg-indigo-500 hover:bg-indigo-400 text-white'
                : 'bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700'
            "
          >
            <Save class="h-3.5 w-3.5" />
            <span>同步引擎</span>
          </button>
        </div>
      </div>
    </div>
  </section>
</template>
