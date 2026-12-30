<!-- 等你处理的事：每条写清是什么、为什么急、点哪里。急的放前面 -->
<template>
  <ul v-if="items.length" class="work">
    <li v-for="i in items" :key="i.key" @click="emit('open', i)">
      <span class="tag"><StatusTag :status="i.status" :label="i.label" /></span>
      <div>
        <b>{{ i.title }}</b>
        <p :class="{ 'is-urgent': i.urgent }">{{ i.brief }}</p>
      </div>
      <ElButton :type="i.urgent ? 'primary' : undefined" @click.stop="emit('open', i)">{{
        i.action
      }}</ElButton>
    </li>
  </ul>
  <p v-else class="none">都处理完了，现在没有要你做的事。</p>
</template>

<script setup lang="ts">
  import StatusTag from '../status-tag/index.vue'
  import type { Status } from '../status-tag/statuses'

  defineOptions({ name: 'WorkList' })
  export interface WorkItem {
    key: string
    status: Status
    /** 标签上的字，不写就用状态本来的字 */
    label?: string
    title: string
    brief: string
    /** 按钮上的字 */
    action: string
    /** 今天不做就有损失。只有它用蓝色按钮，最多标一条 */
    urgent?: boolean
    /** 点了去哪一页 */
    to?: string
  }
  defineProps<{ items: WorkItem[] }>()
  const emit = defineEmits<{ open: [item: WorkItem] }>()
</script>

<style scoped lang="scss">
  li {
    display: grid;
    grid-template-columns: 110px minmax(0, 1fr) auto;
    gap: 12px;
    align-items: center;
    padding: 10px 0;
    cursor: pointer;
    border-top: 1px solid var(--line);
  }
  li:first-child {
    padding-top: 0;
    border-top: 0;
  }
  li:last-child {
    padding-bottom: 0;
  }
  b {
    font-size: var(--text-main);
    font-weight: 600;
    color: var(--title);
  }
  p {
    margin-top: 2px;
    font-size: var(--text-sub);
    color: var(--muted);
  }
  .is-urgent {
    font-weight: 600;
    color: var(--bad);
  }
  .none {
    font-size: var(--text-main);
  }
  @media (width <= 560px) {
    li {
      grid-template-columns: minmax(0, 1fr) auto;
    }
    .tag {
      grid-column: 1 / -1;
    }
  }
</style>
