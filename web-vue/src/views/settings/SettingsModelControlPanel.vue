<template>
  <div class="settings-model-control">
    <div class="settings-model-control-head">
      <div>
        <p class="ui-section-title">模型控制</p>
        <p class="mt-1 text-xs text-muted-foreground">
          勾选的模型会对通过 /v1/models 对外提供，并被推理接口接受；取消勾选的模型将从清单隐藏，直接调用也会被拒绝（404 model_not_found）。
          修改后请点击页顶「保存设置」生效。
        </p>
      </div>
      <div class="settings-model-control-actions">
        <Button size="sm" variant="outline" :disabled="catalogLoading || !catalog" @click="reloadCatalog">
          {{ catalogLoading ? '读取中...' : '刷新目录' }}
        </Button>
        <Button
          size="sm"
          variant="outline"
          :disabled="!hasExplicitSelection"
          @click="clearSelection"
        >
          恢复自动发现
        </Button>
      </div>
    </div>

    <SurfaceBox density="compact">
      <p class="text-xs leading-5 text-muted-foreground">
        <template v-if="!hasExplicitSelection">
          当前未做任何筛选，模型清单完全跟随默认与账号自动发现（全部放行）。
          勾选任意模型并保存后即切换为「手动固定」模式，此后新账号发现的模型需手动勾选才会出现。
        </template>
        <template v-else>
          手动固定模式：仅放行勾选的模型。若全部取消勾选并保存，将回到自动发现模式（等于全部放行）。
        </template>
      </p>
    </SurfaceBox>

    <PageLoadingState
      v-if="catalogLoading && !catalog"
      compact
      title="正在读取模型目录"
      description="加载当前可用模型与来源。"
    />

    <StateBlock
      v-else-if="catalogError && !catalog"
      compact
      dashed
      :title="catalogError"
      description="无法读取模型目录，请刷新重试。"
    />

    <template v-else-if="catalog">
      <FormSection title="对话模型">
        <template #label-extra>
          <MetaChip size="xs" tone="muted" variant="outline">生效 {{ selectedChatModels.length }} / 候选 {{ chatCandidates.length }}</MetaChip>
        </template>
        <div class="settings-model-grid">
          <label
            v-for="item in chatCandidates"
            :key="item.id"
            class="settings-model-item"
            :class="{ 'is-checked': item.selected }"
          >
            <Checkbox
              :model-value="item.selected"
              @update:model-value="toggleChatModel(item.id, Boolean($event))"
            >
              {{ item.id }}
            </Checkbox>
            <span class="settings-model-badges">
              <MetaChip v-if="item.isDefault" size="xs" tone="info" variant="outline">默认</MetaChip>
              <MetaChip v-if="item.source !== 'fallback'" size="xs" tone="muted" variant="outline">{{ sourceLabel(item.source) }}</MetaChip>
            </span>
          </label>
        </div>
      </FormSection>

      <FormSection title="图像模型">
        <template #label-extra>
          <MetaChip size="xs" tone="muted" variant="outline">生效 {{ selectedImageModels.length }} / 候选 {{ imageCandidates.length }}</MetaChip>
        </template>
        <div class="settings-model-grid">
          <label
            v-for="item in imageCandidates"
            :key="item.id"
            class="settings-model-item"
            :class="{ 'is-checked': item.selected }"
          >
            <Checkbox
              :model-value="item.selected"
              @update:model-value="toggleImageModel(item.id, Boolean($event))"
            >
              {{ item.id }}
            </Checkbox>
            <span class="settings-model-badges">
              <MetaChip v-if="item.isDefault" size="xs" tone="info" variant="outline">默认</MetaChip>
              <MetaChip v-if="item.source !== 'fallback'" size="xs" tone="muted" variant="outline">{{ sourceLabel(item.source) }}</MetaChip>
            </span>
          </label>
        </div>
      </FormSection>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { Button, Checkbox, FormSection } from 'nanocat-ui'
import MetaChip from '@/components/ai/MetaChip.vue'
import PageLoadingState from '@/components/ai/PageLoadingState.vue'
import StateBlock from '@/components/ai/StateBlock.vue'
import SurfaceBox from '@/components/ai/SurfaceBox.vue'
import { modelsApi, type ModelCatalogResponse } from '@/api/models'
import { errorMessage } from '@/lib/errorMessage'
import type { Settings } from '@/types/api'

type ModelCandidate = {
  id: string
  selected: boolean
  isDefault: boolean
  source: 'config' | 'accounts' | 'fallback'
}

const props = defineProps<{
  settings: Settings
}>()

const catalog = ref<ModelCatalogResponse | null>(null)
const catalogLoading = ref(false)
const catalogError = ref('')

const selectedChatModels = computed<string[]>(() => props.settings.model_catalog?.chat_models ?? [])
const selectedImageModels = computed<string[]>(() => props.settings.model_catalog?.image_models ?? [])
const hasExplicitSelection = computed(() => selectedChatModels.value.length > 0 || selectedImageModels.value.length > 0)

function effectiveSource(kind: 'chat' | 'image'): 'config' | 'accounts' | 'fallback' {
  if (!catalog.value) return 'fallback'
  return catalog.value.source[kind]
}

const chatCandidates = computed<ModelCandidate[]>(() => {
  const explicit = selectedChatModels.value
  const following = explicit.length === 0
  const active = new Set(following ? (catalog.value?.chat_models ?? []) : explicit)
  const pool = catalog.value?.available_chat_models?.length
    ? catalog.value.available_chat_models
    : (catalog.value?.chat_models ?? [])
  const known = new Set(pool)
  // Explicitly selected models must stay visible even if discovery missed them.
  for (const model of explicit) known.add(model)
  const defaultModel = catalog.value?.defaults.chat_model ?? ''
  return Array.from(known).map((id) => ({
    id,
    selected: active.has(id),
    isDefault: id === defaultModel,
    source: effectiveSource('chat'),
  }))
})

const imageCandidates = computed<ModelCandidate[]>(() => {
  const explicit = selectedImageModels.value
  const following = explicit.length === 0
  const active = new Set(following ? (catalog.value?.image_models ?? []) : explicit)
  const pool = catalog.value?.available_image_models?.length
    ? catalog.value.available_image_models
    : (catalog.value?.image_models ?? [])
  const known = new Set(pool)
  for (const model of explicit) known.add(model)
  const defaultModel = catalog.value?.defaults.image_model ?? ''
  return Array.from(known).map((id) => ({
    id,
    selected: active.has(id),
    isDefault: id === defaultModel,
    source: effectiveSource('image'),
  }))
})

function commitSelection(chatModels: string[], imageModels: string[]) {
  props.settings.model_catalog = {
    chat_models: chatModels,
    image_models: imageModels,
  }
}

function toggleChatModel(id: string, checked: boolean) {
  const explicit = selectedChatModels.value.length > 0
  const following = explicit ? (catalog.value?.chat_models ?? []) : chatCandidates.value.filter((item) => item.selected).map((item) => item.id)
  const current = explicit ? [...selectedChatModels.value] : [...following]
  const next = current.filter((model) => model !== id)
  if (checked && !next.includes(id)) next.push(id)
  commitSelection(next, selectedImageModels.value)
}

function toggleImageModel(id: string, checked: boolean) {
  const explicit = selectedImageModels.value.length > 0
  const following = explicit ? (catalog.value?.image_models ?? []) : imageCandidates.value.filter((item) => item.selected).map((item) => item.id)
  const current = explicit ? [...selectedImageModels.value] : [...following]
  const next = current.filter((model) => model !== id)
  if (checked && !next.includes(id)) next.push(id)
  commitSelection(selectedChatModels.value, next)
}

function clearSelection() {
  commitSelection([], [])
}

async function reloadCatalog() {
  catalogLoading.value = true
  catalogError.value = ''
  try {
    catalog.value = await modelsApi.catalog()
  } catch (error) {
    catalogError.value = errorMessage(error, '模型目录读取失败')
  } finally {
    catalogLoading.value = false
  }
}

function sourceLabel(source: ModelCandidate['source']): string {
  if (source === 'config') return '已固定'
  if (source === 'accounts') return '账号发现'
  return '默认'
}

watch(() => props.settings, (value) => {
  if (value && !value.model_catalog) {
    value.model_catalog = { chat_models: [], image_models: [] }
  }
}, { immediate: true })

onMounted(() => {
  void reloadCatalog()
})
</script>

<style scoped>
.settings-model-control {
  display: grid;
  gap: 0.9rem;
}

.settings-model-control-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 0.75rem;
}

.settings-model-control-actions {
  display: flex;
  flex: 0 0 auto;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 0.45rem;
}

.settings-model-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: 0.5rem;
}

.settings-model-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  border: 1px solid hsl(var(--border));
  border-radius: 8px;
  background: hsl(var(--card));
  padding: 0.5rem 0.7rem;
  cursor: pointer;
  transition:
    background-color 0.16s ease,
    border-color 0.16s ease;
}

.settings-model-item.is-checked {
  border-color: hsl(var(--primary) / 0.45);
}

.settings-model-item:hover {
  border-color: hsl(var(--border) / 0.86);
}

.settings-model-badges {
  display: inline-flex;
  align-items: center;
  gap: 0.3rem;
}
</style>
