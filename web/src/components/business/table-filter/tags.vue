<!-- 已选条件：每个都能单独去掉，也能一次清空 -->
<template>
  <div v-if="active.length" class="filter-tags" role="group" aria-label="已选条件">
    <ElTag v-for="t in active" :key="t.key" type="primary" closable @close="clear(t.key)">{{
      t.text
    }}</ElTag>
    <ElButton link type="primary" @click="active.forEach((t) => clear(t.key))">清空</ElButton>
  </div>
  <slot v-else />
</template>

<script setup lang="ts">
  import { describe, isActive, splitCodes, type FilterItem, type FilterModel } from './types'

  defineOptions({ name: 'TableFilterTags' })

  const props = defineProps<{ items: FilterItem[]; fields?: { label: string; value: string }[] }>()
  const model = defineModel<FilterModel>({ required: true })

  const active = computed(() => {
    const list = props.items
      .filter((i) => isActive(model.value[i.key]))
      .map((i) => ({ key: i.key, text: `${i.label}：${describe(i, model.value[i.key])}` }))
    const k = model.value.keyword
    if (k) {
      const codes = splitCodes(k)
      const where = props.fields?.find((f) => f.value === model.value.field)?.label ?? '搜索'
      list.unshift({ key: 'keyword', text: `${where}：${codes ? `${codes.length} 个编号` : k}` })
    }
    return list
  })
  const clear = (key: string) => delete model.value[key]
</script>

<style scoped lang="scss">
  .filter-tags {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    align-items: center;
  }
  .filter-tags .el-button {
    margin: 0;
  }
</style>
