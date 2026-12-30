<!-- 保存规则前，把改了什么、改了以后会怎样说清楚。改一套和改一家店都用它 -->
<template>
  <ElDialog v-model="open" :title="title" width="min(620px, 94%)">
    <div v-for="e in items" :key="e.what" class="change">
      <b>{{ e.what }}</b>
      <p v-if="e.then">{{ e.then }}</p>
      <p v-if="e.apart" class="note">{{ e.apart }} 单独改过这一项，不跟着变。</p>
    </div>
    <p class="note last"
      >系统现在只读店铺。规则先存着，上架和改价格、库存的功能做好以后才按它做。</p
    >
    <template #footer>
      <ElButton @click="open = false">再改改</ElButton>
      <ElButton type="primary" :loading="busy" @click="emit('ok')">{{ ok }}</ElButton>
    </template>
  </ElDialog>
</template>

<script setup lang="ts">
  export interface Change {
    what: string
    /** 改了以后会怎样 */
    then?: string
    /** 哪几家店单独改过，不跟着变 */
    apart?: string
  }
  defineOptions({ name: 'ChangesDialog' })
  defineProps<{ title: string; items: Change[]; ok: string; busy?: boolean }>()
  const emit = defineEmits<{ ok: [] }>()
  const open = defineModel<boolean>({ required: true })
</script>

<style scoped>
  .change {
    padding: 8px 0;
    border-bottom: 1px solid var(--el-border-color-lighter);
  }
  .change b {
    font-size: var(--text-main);
    font-weight: 500;
    color: var(--title);
  }
  .change p:not(.note) {
    font-size: var(--text-main);
    color: var(--body);
  }
  .note {
    font-size: var(--text-sub);
    line-height: 1.7;
    color: var(--muted);
  }
  .last {
    margin-top: 12px;
  }
</style>
