<!-- 操作记录：谁、什么时候、做了什么、凭什么。系统自动做的也要写。新的在最上面 -->
<template>
  <section>
    <h3 v-if="title">{{ title }}</h3>
    <ElTimeline>
      <ElTimelineItem
        v-for="(i, n) in items"
        :key="n"
        :timestamp="`${i.at}，${i.who}`"
        :type="n ? undefined : 'primary'"
        placement="top"
      >
        {{ i.what }}
        <p v-if="i.why">{{ i.why }}</p>
      </ElTimelineItem>
    </ElTimeline>
  </section>
</template>

<script setup lang="ts">
  defineOptions({ name: 'HistoryList' })
  export interface HistoryItem {
    at: string
    /** 人名，或“系统” */
    who: string
    what: string
    /** 依据或原因 */
    why?: string
  }
  withDefaults(defineProps<{ items: HistoryItem[]; title?: string }>(), { title: '操作记录' })
</script>

<style scoped lang="scss">
  h3 {
    margin-bottom: 8px;
    font-size: var(--text-block);
    font-weight: 700;
    color: var(--el-text-color-primary);
  }
  p {
    margin-top: 2px;
    font-size: var(--text-sub);
    color: var(--muted);
  }
  :deep(.el-timeline-item:last-child) {
    padding-bottom: 0;
  }
</style>
