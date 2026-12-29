<!-- 关键数字：详情最上面一排，不用往下找。最多 5 个，变了的在下面写变化 -->
<template>
  <ElDescriptions class="key-numbers" direction="vertical" :column="items.length" border>
    <ElDescriptionsItem v-for="i in items" :key="i.label" :label="i.label">
      <RouterLink v-if="i.to" :to="i.to"
        ><b>{{ i.value }}</b></RouterLink
      >
      <b v-else :class="i.tone && `is-${i.tone}`">{{ i.value }}</b>
      <small v-if="i.note" :class="i.noteTone && `is-${i.noteTone}`">{{ i.note }}</small>
    </ElDescriptionsItem>
  </ElDescriptions>
</template>

<script setup lang="ts">
  defineOptions({ name: 'KeyNumbers' })
  type Tone = 'good' | 'bad' | 'muted'
  export interface KeyNumber {
    label: string
    value: string | number
    tone?: Tone
    /** 数字下面的一句补充，例如“涨 $1.56” */
    note?: string
    noteTone?: Tone
    /** 点数字去哪一页看明细 */
    to?: string
  }
  defineProps<{ items: KeyNumber[] }>()
</script>

<style scoped lang="scss">
  a b {
    color: var(--el-color-primary);
  }
  .key-numbers :deep(.el-descriptions__cell) {
    vertical-align: top;
  }
  .key-numbers :deep(.el-descriptions__label) {
    font-size: var(--text-sub) !important;
  }
  b {
    display: block;
    font-size: 15px;
    font-weight: 600;
    font-variant-numeric: tabular-nums;
    color: var(--title);
  }
  b.is-good {
    color: var(--ok);
  }
  b.is-bad {
    color: var(--bad);
  }
  b.is-muted {
    font-size: var(--text-main);
    font-weight: 400;
    color: var(--muted);
  }
  small {
    display: block;
    font-size: var(--text-sub);
    line-height: 16px;
    color: var(--muted);
  }
  small.is-good {
    color: var(--ok);
  }
  small.is-bad {
    color: var(--bad);
  }
</style>
