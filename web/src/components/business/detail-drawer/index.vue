<!-- 侧边详情：点一行从右边打开。内容分组写在 sections，按钮放 footer 插槽 -->
<template>
  <ElDrawer v-model="open" header-class="mb-0!" size="min(500px, 100%)" :title="title">
    <div class="detail">
      <div v-if="total && total > 1" class="turn">
        <span>第 {{ index + 1 }} {{ unit }}，共 {{ total }} {{ unit }}</span>
        <ElButton size="small" :disabled="index < 1" @click="emit('turn', index - 1)"
          >上一{{ unit }}</ElButton
        >
        <ElButton size="small" :disabled="index >= total - 1" @click="emit('turn', index + 1)"
          >下一{{ unit }}</ElButton
        >
      </div>
      <slot />
      <ElDescriptions
        v-for="s in sections"
        :key="s.title"
        :title="s.title"
        :column="1"
        border
        label-width="110"
      >
        <ElDescriptionsItem v-for="i in s.items" :key="i.label" :label="i.label">
          <CopyText v-if="i.copy && i.value" :value="String(i.value)" />
          <ElLink v-else-if="i.href" type="primary" :href="i.href" target="_blank">{{
            i.value
          }}</ElLink>
          <span v-else :class="i.tone && `is-${i.tone}`">{{ i.value }}</span>
        </ElDescriptionsItem>
      </ElDescriptions>
      <HistoryList v-if="history?.length" :items="history" />
    </div>
    <template #footer
      ><div class="actions"><slot name="footer" /></div
    ></template>
  </ElDrawer>
</template>

<script setup lang="ts">
  import CopyText from '../copy-text/index.vue'
  import HistoryList, { type HistoryItem } from '../history-list/index.vue'

  defineOptions({ name: 'DetailDrawer' })

  export interface DetailSection {
    title: string
    items: {
      label: string
      value: string | number
      tone?: 'good' | 'bad' | 'muted'
      /** 点一下就复制 */
      copy?: boolean
      /** 点了在新页打开 */
      href?: string
    }[]
  }
  withDefaults(
    defineProps<{
      title?: string
      sections?: DetailSection[]
      /** 谁在什么时候做过什么，放在最后 */
      history?: HistoryItem[]
      /** 传了 total 就能不关窗口看上一条、下一条 */
      index?: number
      total?: number
      unit?: string
    }>(),
    { index: 0, unit: '条' }
  )
  const emit = defineEmits<{ turn: [index: number] }>()
  const open = defineModel<boolean>({ required: true })
</script>

<style scoped lang="scss">
  .turn {
    display: flex;
    gap: 8px;
    align-items: center;
    margin-bottom: -8px;
    font-size: var(--text-sub);
    color: var(--muted);
  }
  .turn span {
    flex: 1;
  }
  .turn .el-button {
    margin: 0;
  }
  .detail {
    display: flex;
    flex-direction: column;
    gap: 16px;
  }
  .is-good,
  .is-bad,
  .is-muted {
    font-weight: 600;
  }
  .is-good {
    color: var(--ok);
  }
  .is-bad {
    color: var(--bad);
  }
  .is-muted {
    color: var(--muted);
  }
  .actions {
    display: flex;
    gap: 8px;
    font-size: var(--text-main);
    color: var(--muted);
    text-align: left;
  }
  .actions :deep(.el-button) {
    flex: 1;
    margin: 0;
  }
</style>
