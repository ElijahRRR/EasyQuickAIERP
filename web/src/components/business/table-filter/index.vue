<!-- 表格筛选：搜索框 + 常用条件 + 更多筛选。改了马上生效，不用再点“查询” -->
<template>
  <div class="table-filter">
    <div class="bar">
      <ElInput
        v-model="keyword"
        class="keyword"
        :prefix-icon="Search"
        :placeholder="placeholder"
        aria-label="搜索"
        clearable
        @paste="onPaste"
      >
        <template v-if="fields.length" #prepend>
          <ElSelect
            :model-value="model.field ?? ''"
            class="field"
            aria-label="搜哪个字段"
            :empty-values="[null, undefined]"
            @update:model-value="(v: string) => (model.field = v || undefined)"
          >
            <ElOption label="全部字段" value="" />
            <ElOption v-for="f in fields" :key="f.value" v-bind="f" />
          </ElSelect>
        </template>
      </ElInput>
      <template v-for="item in items" :key="item.key">
        <ElDatePicker
          v-if="item.type === 'daterange'"
          v-model="(model as any)[item.key]"
          class="date"
          v-bind="dateProps(item)"
        />
        <ElSelect
          v-else
          v-model="(model as any)[item.key]"
          class="quick"
          :placeholder="`全部${item.label}`"
          :aria-label="item.label"
          :multiple="item.type === 'select'"
          collapse-tags
          clearable
        >
          <ElOption v-for="o in item.options" :key="o.value" v-bind="o" />
        </ElSelect>
      </template>
      <ElButton
        v-if="moreItems.length"
        class="more"
        :icon="Filter"
        :type="moreCount ? 'primary' : undefined"
        :plain="!!moreCount"
        :aria-expanded="open"
        @click="open = !open"
      >
        {{ open ? '收起筛选' : '更多筛选' }}{{ moreCount ? ` ${moreCount}` : '' }}
      </ElButton>
      <div v-if="$slots.right" class="right"><slot name="right" /></div>
    </div>
    <ElCollapseTransition>
      <ArtSearchBar
        v-show="open"
        v-model="model"
        class="panel"
        :items="formItems"
        is-expand
        :show-search="false"
        :show-reset="false"
        label-position="top"
        label-width="auto"
      />
    </ElCollapseTransition>
  </div>
</template>

<script setup lang="ts">
  import { Filter, Search } from '@element-plus/icons-vue'
  import { refDebounced } from '@vueuse/core'
  import NumberRange from './number-range.vue'
  import { isActive, type FilterItem, type FilterModel } from './types'

  defineOptions({ name: 'TableFilter' })

  const props = withDefaults(
    defineProps<{
      /** 一直显示的常用条件，建议不超过两个 */
      items?: FilterItem[]
      /** 收在“更多筛选”里的条件 */
      moreItems?: FilterItem[]
      /** 可以单独搜的字段 */
      fields?: { label: string; value: string }[]
      placeholder?: string
    }>(),
    { items: () => [], moreItems: () => [], fields: () => [], placeholder: '搜索' }
  )
  const model = defineModel<FilterModel>({ required: true })
  const open = ref(false)

  // 停下来 300 毫秒再搜，接真实接口时不会每个字都请求一次
  const keyword = ref(model.value.keyword ?? '')
  const settled = refDebounced(keyword, 300)
  watch(settled, (v) => (model.value.keyword = v.trim() || undefined))
  watch(
    () => model.value.keyword,
    (v) => {
      if ((v ?? '') !== keyword.value.trim()) keyword.value = v ?? ''
    }
  )
  // 从表格软件复制的一列编号带换行，单行输入框会把它们粘成一串，这里换成空格
  const onPaste = (e: ClipboardEvent) => {
    const text = e.clipboardData?.getData('text') ?? ''
    if (!/[\r\n]/.test(text.trim())) return
    e.preventDefault()
    keyword.value = text
      .trim()
      .split(/\s*[\r\n]+\s*/)
      .join(' ')
  }

  const day = (offset: number) => {
    const d = new Date()
    d.setDate(d.getDate() + offset)
    return d
  }
  const dateProps = (item: FilterItem) => ({
    type: 'daterange' as const,
    valueFormat: 'YYYY-MM-DD',
    startPlaceholder: item.label,
    endPlaceholder: '结束日期',
    rangeSeparator: '到',
    unlinkPanels: true,
    shortcuts: [
      { text: '今天', value: () => [day(0), day(0)] },
      { text: '昨天', value: () => [day(-1), day(-1)] },
      { text: '最近 7 天', value: () => [day(-6), day(0)] },
      { text: '最近 30 天', value: () => [day(-29), day(0)] }
    ]
  })

  const moreCount = computed(
    () => props.moreItems.filter((i) => isActive(model.value[i.key])).length
  )
  const formItems = computed(() =>
    props.moreItems.map((i) => {
      const base = { key: i.key, label: i.unit ? `${i.label}（${i.unit}）` : i.label }
      if (i.type === 'range') return { ...base, render: NumberRange, props: { label: i.label } }
      if (i.type === 'daterange') return { ...base, type: 'daterange', props: dateProps(i) }
      return {
        ...base,
        type: 'select',
        props: {
          options: i.options,
          multiple: i.type === 'select',
          collapseTags: true,
          clearable: true,
          placeholder: '不限'
        }
      }
    })
  )
</script>

<style scoped lang="scss">
  .table-filter {
    flex-shrink: 0;
  }
  .bar {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
  }
  .keyword {
    width: 320px;
  }
  .field {
    width: 104px;
  }
  .quick {
    width: 170px;
  }
  .bar :deep(.date) {
    flex: none;
    width: 230px;
  }
  .more {
    margin: 0;
  }
  .right {
    margin-left: auto;
  }
  .panel {
    padding: 10px 12px 2px;
    margin-top: 8px;
    background: var(--art-gray-100);
    border: 0;
  }
  .panel :deep(.el-row) {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
  }
  .panel :deep(.el-col) {
    max-width: none;
  }
  .panel :deep(.el-form-item) {
    margin-bottom: 10px;
  }
  // 名字放在上面，多长都不折行，框都对得齐
  .panel :deep(.el-form-item__label) {
    height: 18px !important;
    padding: 0;
    margin-bottom: 4px;
    font-size: var(--text-sub);
    line-height: 18px !important;
    color: var(--muted);
  }
  .panel :deep(.action-column) {
    display: none;
  }
  @media (width <= 640px) {
    .keyword,
    .quick,
    .bar :deep(.date) {
      width: 100%;
    }
  }
</style>
