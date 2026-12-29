<!-- 数字范围：从几到几，两边都可以不填 -->
<template>
  <div class="number-range">
    <ElInputNumber
      :model-value="modelValue?.[0]"
      :controls="false"
      :placeholder="'最低'"
      :aria-label="`${label}最低`"
      @update:model-value="(v) => update(0, v)"
    />
    <span>到</span>
    <ElInputNumber
      :model-value="modelValue?.[1]"
      :controls="false"
      :placeholder="'最高'"
      :aria-label="`${label}最高`"
      @update:model-value="(v) => update(1, v)"
    />
  </div>
</template>

<script setup lang="ts">
  import type { NumberRange } from './types'

  const props = defineProps<{ modelValue?: NumberRange; label?: string }>()
  const emit = defineEmits<{ 'update:modelValue': [value?: NumberRange] }>()

  const update = (i: 0 | 1, v?: number | null) => {
    const next: NumberRange = [props.modelValue?.[0], props.modelValue?.[1]]
    next[i] = v ?? undefined
    emit('update:modelValue', next[0] == null && next[1] == null ? undefined : next)
  }
</script>

<style scoped lang="scss">
  .number-range {
    display: flex;
    gap: 6px;
    align-items: center;
    width: 100%;
    color: var(--art-gray-600);
  }
  .number-range .el-input-number {
    flex: 1;
    width: 0;
  }
  .number-range :deep(.el-input__wrapper) {
    padding: 1px 10px;
  }
  .number-range :deep(.el-input__inner) {
    text-align: left;
  }
</style>
