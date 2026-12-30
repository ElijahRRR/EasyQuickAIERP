<!-- 完整详情页：内容多到侧边放不下时用。左边是会变的数据，右边是不常变的资料和操作记录 -->
<template>
  <div class="detail-page">
    <ElButton link @click="router.back()">返回</ElButton>
    <header>
      <slot name="image" />
      <div class="name">
        <h1>{{ title }}<slot name="status" /></h1>
        <p class="cell-line"><slot name="meta" /></p>
        <FreshNote v-if="freshness" v-bind="freshness" />
      </div>
      <div class="actions"><slot name="actions" /></div>
    </header>
    <div class="body">
      <div><slot /></div>
      <aside><slot name="aside" /></aside>
    </div>
  </div>
</template>

<script setup lang="ts">
  import FreshNote, { type Freshness } from '../fresh-note/index.vue'

  defineOptions({ name: 'DetailPage' })
  defineProps<{ title: string; freshness?: Freshness }>()
  const router = useRouter()
</script>

<style scoped lang="scss">
  .detail-page {
    padding-bottom: 20px;
  }
  header {
    display: flex;
    flex-wrap: wrap;
    gap: 12px;
    align-items: center;
    margin: 4px 0 12px;
  }
  .name {
    flex: 1;
    min-width: 260px;
  }
  h1 {
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    align-items: center;
    font-size: var(--text-page);
    font-weight: 600;
    line-height: 1.4;
    color: var(--title);
  }
  .actions :deep(.el-button) {
    margin: 0 0 0 8px;
  }
  .body {
    display: grid;
    grid-template-columns: minmax(0, 2fr) minmax(300px, 1fr);
    gap: 12px;
    align-items: start;
  }
  .body > * {
    display: grid;
    gap: 12px;
    min-width: 0;
  }
  @media (width <= 1000px) {
    .body {
      grid-template-columns: minmax(0, 1fr);
    }
  }
</style>
