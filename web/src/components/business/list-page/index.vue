<!--
  列表页：标题 + 状态标签页 + 筛选 + 表格 + 分页。所有表格页都用它，页面只写配置和每格显示什么。
  - 数据全在页面里时：data 传全部结果，分页自动处理
  - 数据来自接口时：data 传当前页，另传 total 和 loading，监听 @page 去取下一页
-->
<template>
  <div class="list-page art-full-height">
    <!-- 标题上面的一条，例如“商品从采集到上架” -->
    <slot name="top" />
    <header class="head">
      <div class="name">
        <h1>{{ title }}</h1>
        <p><slot name="summary" /></p>
      </div>
      <div class="right">
        <FreshNote v-if="freshness" v-bind="freshness" />
        <!-- 整页的主要按钮，例如“添加店铺” -->
        <slot name="head" />
      </div>
    </header>

    <ElCard class="art-table-card">
      <ElTabs v-if="tabs?.length" v-model="tab" class="status-tabs">
        <ElTabPane
          v-for="t in tabs"
          :key="t.value"
          :name="t.value"
          :label="`${t.label} ${t.count.toLocaleString()}`"
        />
      </ElTabs>
      <!-- 标签页下面、筛选上面的一条，例如按店铺看进度 -->
      <slot name="strip" />

      <TableFilter
        v-model="filter"
        :fields="fields"
        :items="quick"
        :more-items="more"
        :placeholder="placeholder"
      >
        <template #right>
          <ArtTableHeader
            v-model:columns="columnChecks"
            class="list-head"
            layout="size,columns"
            :loading="false"
          >
            <template #right>
              <ElSelect v-if="sorts?.length" v-model="sort" class="sort" aria-label="排序">
                <ElOption v-for="i in sorts" :key="i.value" :label="i.label" :value="i.value" />
              </ElSelect>
            </template>
          </ArtTableHeader>
        </template>
      </TableFilter>

      <div class="tools" :class="{ 'is-keep': selectable, 'is-picked': count }">
        <template v-if="count">
          <span class="picked"
            >已选{{ all ? '筛选出的全部' : '' }} <b>{{ count }}</b> {{ unit }}</span
          >
          <ElButton v-if="!all && count < everything" link type="primary" @click="pickAll"
            >选中筛选出的全部 {{ everything }} {{ unit }}</ElButton
          >
          <ElButton link type="primary" @click="clearSelection">取消勾选</ElButton>
          <span class="bulk">
            <ElButton
              v-for="(a, n) in shownActions"
              :key="a.key"
              :type="n ? undefined : 'primary'"
              @click="act(a.key)"
              >{{ a.label }}</ElButton
            >
            <ElDropdown v-if="hiddenActions.length" trigger="click" @command="act">
              <ElButton>更多</ElButton>
              <template #dropdown
                ><ElDropdownMenu
                  ><ElDropdownItem v-for="a in hiddenActions" :key="a.key" :command="a.key">{{
                    a.label
                  }}</ElDropdownItem></ElDropdownMenu
                ></template
              >
            </ElDropdown>
            <ElButton
              v-for="a in dangerActions"
              :key="a.key"
              class="danger"
              type="danger"
              plain
              @click="act(a.key)"
              >{{ a.label }}</ElButton
            >
          </span>
        </template>
        <template v-else>
          <TableFilterTags v-model="filter" :items="[...quick, ...more]" :fields="fields">{{
            hint
          }}</TableFilterTags>
          <p v-if="sum" class="total">
            <span
              >共 <b>{{ (total ?? data.length).toLocaleString() }}</b> {{ unit }}</span
            >
            <span v-for="i in sum.items" :key="i.label"
              >{{ i.label }} <b>{{ i.value }}</b></span
            >
            <small v-if="sum.note">{{ sum.note }}</small>
          </p>
        </template>
      </div>

      <ElAlert v-if="error" class="failed" type="error" :closable="false" show-icon>
        <template #title
          >没取到最新数据：{{ error
          }}<ElButton link type="primary" @click="emit('retry')">再试一次</ElButton></template
        >
      </ElAlert>

      <ArtTable
        ref="tableRef"
        :row-key="rowKey"
        :data="pageRows"
        :columns="shownColumns"
        :pagination="pagination"
        :loading="loading"
        row-class-name="list-row"
        :empty-text="error ? '没取到数据，不代表没有' : emptyText"
        @row-click="onRowClick"
        @selection-change="(rows: T[]) => (ticked = rows)"
        @select="onTick"
        @select-all="onTick"
        @pagination:size-change="(size: number) => turn(1, size)"
        @pagination:current-change="(n: number) => turn(n)"
      >
        <template v-for="name in cells" :key="name" #[name]="{ row }"
          ><slot :name="name" :row="row as T"
        /></template>
      </ArtTable>
    </ElCard>
    <slot />
  </div>
</template>

<script setup lang="ts" generic="T extends Record<string, any>">
  import { useTableColumns } from '@/hooks/core/useTableColumns'
  import type { ColumnOption } from '@/types/component'
  import type { BulkAction, BulkPick } from '../bulk-dialog/types'
  import FreshNote, { type Freshness } from '../fresh-note/index.vue'
  import TableFilter from '../table-filter/index.vue'
  import TableFilterTags from '../table-filter/tags.vue'
  import type { FilterItem, FilterModel } from '../table-filter/types'

  defineOptions({ name: 'ListPage' })

  const props = withDefaults(
    defineProps<{
      title: string
      rowKey: string
      data: T[]
      /** prop 就是插槽名：<template #price="{ row }"> */
      columns: ColumnOption[]
      tabs?: { value: string; label: string; count: number }[]
      /** 搜索框能单独搜的字段 */
      fields?: { label: string; value: string }[]
      /** 一直显示的条件，最多两个 */
      quick?: FilterItem[]
      /** 收在“更多筛选”里的条件 */
      more?: FilterItem[]
      placeholder?: string
      /** 没有筛选条件时，表格上方的一句话，例如怎么排序的 */
      hint?: string
      /** 量词，用在“已选 3 单” */
      unit?: string
      emptyText?: string
      /** 哪些行能勾选；不传就没有勾选列。不能勾的，要在状态那一格写明原因 */
      selectable?: (row: T) => boolean
      /** 勾选后出现的按钮，点了触发 @bulk */
      actions?: BulkAction[]
      total?: number
      loading?: boolean
      /** 怎么排序。一格里有几个数字，点表头说不清按哪个排，所以写成一句话来选 */
      sorts?: { label: string; value: string }[]
      /** 筛选结果的合计。没算进去的写在 note */
      sum?: { items: { label: string; value: string }[]; note?: string }
      /** 数据更新到几点、哪几家店没更新 */
      freshness?: Freshness
      /** 取数据失败的原因。有它就不会显示“没有内容” */
      error?: string
    }>(),
    {
      quick: () => [],
      more: () => [],
      actions: () => [],
      placeholder: '输入文字，或粘贴多个编号',
      unit: '条',
      emptyText: '没有符合条件的内容'
    }
  )
  const emit = defineEmits<{
    open: [row: T]
    bulk: [action: string, pick: BulkPick<T>]
    retry: []
    page: [page: { current: number; size: number }]
  }>()
  const tab = defineModel<string>('tab')
  const sort = defineModel<string>('sort')
  const filter = defineModel<FilterModel>('filter', { required: true })

  const tableRef = ref()
  const onRowClick = (row: T, column?: { type?: string }) =>
    column?.type !== 'selection' && emit('open', row)

  // 勾选：翻页会保留；换标签页、换条件、换排序就清空，避免误操作看不见的数据
  const ticked = ref<T[]>([]) as Ref<T[]>
  const all = ref(false)
  const except = ref<string[]>([])
  const idOf = (row: T) => String(row[props.rowKey])
  const canPick = computed(() => props.data.filter((r) => props.selectable?.(r)))
  /** 一共能选几条。接口分页时只有后端知道哪些不能做，预览里会写 */
  const everything = computed(() => props.total ?? canPick.value.length)
  const picked = computed(() =>
    all.value && !remote.value
      ? canPick.value.filter((r) => !except.value.includes(idOf(r)))
      : ticked.value
  )
  const count = computed(() =>
    all.value ? everything.value - except.value.length : ticked.value.length
  )
  const clearSelection = () => {
    all.value = false
    except.value = []
    tableRef.value?.elTableRef?.clearSelection()
  }
  const tickPage = async () => {
    await nextTick()
    for (const row of pageRows.value)
      if (props.selectable?.(row) && !except.value.includes(idOf(row)))
        tableRef.value?.elTableRef?.toggleRowSelection(row, true)
  }
  const pickAll = () => {
    all.value = true
    except.value = []
    tickPage()
  }
  // 选了全部以后又去掉几条：记下去掉的是谁
  const onTick = (rows: T[]) => {
    if (!all.value) return
    const on = new Set(rows.map(idOf))
    const page = pageRows.value.filter((r) => props.selectable?.(r)).map(idOf)
    except.value = [
      ...except.value.filter((id) => !page.includes(id)),
      ...page.filter((id) => !on.has(id))
    ]
  }
  const shownActions = computed(() => props.actions.filter((a) => !a.danger).slice(0, 3))
  const hiddenActions = computed(() => props.actions.filter((a) => !a.danger).slice(3))
  const dangerActions = computed(() => props.actions.filter((a) => a.danger))
  const act = (key: string) =>
    emit('bulk', key, {
      rows: [...picked.value],
      all: all.value,
      except: [...except.value],
      count: count.value
    })
  defineExpose({ clearSelection })

  const { columns: shownColumns, columnChecks } = useTableColumns(() => [
    ...(props.selectable
      ? [
          {
            type: 'selection' as const,
            width: 40,
            selectable: props.selectable,
            reserveSelection: true
          }
        ]
      : []),
    ...props.columns.map((c) => ({ ...c, useSlot: true }))
  ])
  const cells = computed(() => props.columns.map((c) => c.prop!))

  const remote = computed(() => props.total != null)
  const pagination = reactive({ current: 1, size: 20, total: 0 })
  watchEffect(() => (pagination.total = props.total ?? props.data.length))
  const pageRows = computed(() =>
    remote.value
      ? props.data
      : props.data.slice(
          (pagination.current - 1) * pagination.size,
          pagination.current * pagination.size
        )
  )
  const turn = (current: number, size = pagination.size) => {
    Object.assign(pagination, { current, size })
    emit('page', { current, size })
  }
  watch(pageRows, () => all.value && tickPage())
  // 换了状态或条件，回到第一页，并取消勾选
  watch([tab, filter, sort], () => (clearSelection(), turn(1)), { deep: true })
</script>

<style scoped lang="scss">
  .failed {
    flex-shrink: 0;
    margin-top: 12px;
  }
  .head {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 16px;
    align-items: flex-end;
    justify-content: space-between;
    margin-bottom: 8px;
  }
  .name {
    display: flex;
    flex-wrap: wrap;
    gap: 0 12px;
    align-items: baseline;
  }
  .head h1 {
    font-size: var(--text-page);
    font-weight: 600;
    line-height: 1.4;
    color: var(--title);
  }
  .right {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 12px;
    align-items: center;
  }
  .name p {
    font-size: var(--text-main);
    color: var(--muted);
  }
  // 标签页和筛选也占高度，表格只用剩下的部分，分页才不会被挤出卡片
  .art-table-card :deep(.el-card__body) {
    display: flex;
    flex-direction: column;
  }
  .art-table-card :deep(.art-table) {
    display: flex;
    flex: 1;
    flex-direction: column;
    min-height: 0;
  }
  .art-table-card :deep(.pagination) {
    margin-top: 10px;
  }
  .art-table-card :deep(.el-table) {
    flex: 1;
    margin-top: 6px;
    height: auto !important;
    min-height: 0;
  }
  // 窗口窄或矮时，展开筛选会把表格挤没，改成整页滚动
  @media (width <= 900px), (height <= 760px) {
    .list-page {
      height: auto;
    }
    .art-table-card :deep(.art-table) {
      min-height: 360px;
    }
  }
  .status-tabs {
    flex-shrink: 0;
    margin-top: -8px;
  }
  .status-tabs :deep(.el-tabs__content) {
    display: none;
  }
  .status-tabs :deep(.el-tabs__header) {
    margin-bottom: 10px;
  }
  .status-tabs :deep(.el-tabs__nav-wrap::after) {
    height: 1px;
  }
  .list-head {
    height: var(--control);
  }
  .list-head:not(:has(.sort)) {
    margin-right: -10px;
  }
  .total {
    display: flex;
    flex-wrap: wrap;
    gap: 0 16px;
    align-items: baseline;
  }
  .total b {
    font-variant-numeric: tabular-nums;
    color: var(--title);
  }
  .total small {
    font-size: var(--text-sub);
  }
  .sort {
    width: 160px;
    margin-left: 10px;
  }
  .tools {
    display: flex;
    flex-shrink: 0;
    flex-wrap: wrap;
    gap: 4px 12px;
    align-items: center;
    font-size: var(--text-main);
    color: var(--muted);
  }
  .tools:not(:empty) {
    min-height: 26px;
    margin-top: 8px;
  }
  .tools :deep(.el-button) {
    margin: 0;
  }
  // 能勾选的表格一直留着这一行，勾选时表格不会往下跳
  .tools.is-keep {
    min-height: 34px;
    margin-top: 6px;
  }
  .is-picked {
    padding: 2px 4px 2px 10px;
    background: var(--primary-soft);
    border-radius: var(--radius-button);
  }
  .picked {
    color: var(--title);
  }
  .bulk {
    display: flex;
    flex: 1;
    flex-wrap: wrap;
    gap: 8px;
  }
  .bulk .danger {
    margin-left: auto;
  }
  :deep(.list-row) {
    cursor: pointer;
  }
</style>
