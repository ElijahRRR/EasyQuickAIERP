<!-- 待审订单：机审拿不准的由你定。点开看依据，定完自动到下一单 -->
<template>
  <ListPage
    ref="page"
    v-model:tab="tab"
    v-model:filter="filter"
    title="待审订单"
    row-key="id"
    unit="单"
    hint="快到发货时间的排在前面"
    :empty-text="emptyText"
    :tabs="tabs"
    :fields="FIELDS"
    :quick="quick"
    :more="MORE"
    :data="got?.rows ?? []"
    :total="got?.total ?? 0"
    :loading="loading"
    :error="error"
    :columns="COLUMNS"
    :freshness="fresh"
    :selectable="pickable"
    :actions="actions"
    @bulk="bulk"
    @open="show"
    @page="turn"
    @retry="load"
  >
    <template #summary>{{ say }}</template>
    <template #head
      ><ElButton @click="router.push('/orders/settings')">审核设置</ElButton></template
    >

    <template #image="{ row }"><ProductImage :src="mainOf(row).image" :size="40" /></template>
    <template #product="{ row }">
      <button type="button" class="cell-title" :title="titleOf(row)" @click.stop="show(row)">{{
        titleOf(row)
      }}</button>
      <p class="cell-line"
        ><span><CopyText :value="row.po" /></span><span>{{ row.shopName }}</span
        ><span>{{ piecesOf(row) }}</span
        ><span v-if="mainOf(row).asin"><CopyText label="ASIN" :value="mainOf(row).asin!" /></span
      ></p>
    </template>
    <template #money="{ row }">
      <p class="cell-line is-main"
        ><span
          >售价 <b>{{ usd(moneyOf(row).price, '没读到') }}</b></span
        ><span
          >利润
          <b :class="`is-${toneOf(moneyOf(row).profit)}`">{{ usd(moneyOf(row).profit) }}</b></span
        ></p
      >
      <p class="cell-line"
        ><span>成本 {{ usd(moneyOf(row).cost) }}</span
        ><span>限价 {{ usd(moneyOf(row).cap) }}</span></p
      >
    </template>
    <template #machine="{ row }">
      <span>{{ MACHINE[mainOf(row).machine ?? 'waiting'] }}</span>
      <p class="cell-line reason">{{ mainOf(row).reason }}</p>
    </template>
    <template #time="{ row }">
      <p class="cell-line is-main"
        ><b :class="{ 'is-bad': (hoursLeft(row) ?? 99) < 12 }">{{ leftText(hoursLeft(row)) }}</b></p
      >
      <p class="cell-line"
        ><span v-if="mainOf(row).decision"
          >{{ mainOf(row).decidedBy }} {{ when(mainOf(row).decidedAt) }} 定的</span
        ><span v-else>{{ when(row.orderedAt) }} 下单</span
        ><span v-if="row.lines.some((l) => l.changed)" class="is-warn">依据变了</span></p
      >
    </template>

    <OrderDrawer
      v-model="drawer"
      :order="current"
      :index="position"
      :total="position < 0 ? 0 : (got?.rows.length ?? 0)"
      @turn="(i) => got && show(got.rows[i])"
      @changed="load"
    >
      <template #footer="{ line }">
        <template v-if="line?.decision">
          <span class="done"
            >{{ line.decidedBy }}标为“{{ DECISIONS[line.decision] }}”<template v-if="line.note"
              >：{{ line.note }}</template
            ></span
          >
          <ElButton :loading="busy" @click="undo([line.id])">改回等你决定</ElButton>
        </template>
        <template v-else-if="line?.open && current">
          <ElButton :disabled="busy" @click="recheck([line.id])">重新采价格</ElButton>
          <ElButton :loading="busy" @click="decide('reject', [current])">建议拒绝</ElButton>
          <ElButton type="primary" :loading="busy" @click="decide('pass', [current])"
            >通过</ElButton
          >
        </template>
        <template v-else>{{
          line?.status === 'Cancelled' ? '客户已经取消，不用处理。' : '已经发货，不用处理。'
        }}</template>
      </template>
    </OrderDrawer>
  </ListPage>
</template>

<script setup lang="ts">
  import { ElMessageBox } from 'element-plus'
  import {
    decideLines,
    getReview,
    recheckLines,
    undoLines,
    type Decision,
    type Done,
    type Order,
    type ReviewPage,
    type ReviewTab
  } from '@/api/orders'
  import type { BulkPick } from '@/components/business/bulk-dialog/types'
  import { doneWithUndo } from '@/components/business/bulk-dialog/undo'
  import CopyText from '@/components/business/copy-text/index.vue'
  import ListPage from '@/components/business/list-page/index.vue'
  import { STATUS } from '@/components/business/status-tag/statuses'
  import type { FilterItem } from '@/components/business/table-filter/types'
  import { useTodoStore } from '@/store/modules/todo'
  import { newRequestId } from '@/utils/http'
  import { when } from '@/utils/when'
  import {
    canDecide,
    canUndo,
    DECISIONS,
    FIELDS,
    hoursLeft,
    LEFT,
    leftText,
    MACHINE,
    mainOf,
    moneyOf,
    piecesOf,
    queryOf,
    REASONS,
    titleOf,
    toneOf,
    usd
  } from '../data'
  import OrderDrawer from '../modules/order-drawer.vue'
  import ProductImage from '../modules/product-image.vue'
  import { useOrders } from '../use-orders'

  defineOptions({ name: 'OrdersReview' })
  const router = useRouter()
  const todo = useTodoStore()

  const COLUMNS = [
    { prop: 'image', label: '图', width: 60 },
    { prop: 'product', label: '订单和商品', minWidth: 290 },
    { prop: 'money', label: '钱', width: 210 },
    { prop: 'machine', label: '机审', minWidth: 230 },
    { prop: 'time', label: '时间', width: 200 }
  ]
  const MORE: FilterItem[] = [
    {
      key: 'code',
      label: '机审原因',
      type: 'select',
      options: Object.entries(REASONS).map(([value, label]) => ({ value, label }))
    },
    LEFT
  ]
  const TABS: ReviewTab[] = ['decide', 'waiting', 'reject', 'pass']

  const page = ref<{ clearSelection: () => void }>()
  const {
    tab,
    filter,
    got,
    query,
    loading,
    error,
    load,
    turn,
    quick,
    fresh,
    pulling,
    drawer,
    current,
    position,
    show
  } = useOrders<ReviewPage>({
    ask: getReview,
    tab: 'decide',
    waiting: (r) => !!r.tabs.waiting
  })
  const filtered = computed(() =>
    Object.values(queryOf(filter.value, null)).some((v) => v !== undefined)
  )
  // 没有筛选时，菜单上的数字跟着这一页变
  watch(got, (r) => r && !filtered.value && (todo.orders = r.tabs.decide))
  const all = computed(() => TABS.reduce((n, t) => n + (got.value?.tabs[t] ?? 0), 0))
  const tabs = computed(() => [
    ...TABS.map((t) => ({
      value: t as string,
      label: STATUS[t].text,
      count: got.value?.tabs[t] ?? 0
    })),
    { value: 'all', label: '全部', count: all.value }
  ])
  // 当前状态里没有，但别的状态里有时，告诉用户去哪找
  const emptyText = computed(() =>
    tab.value !== 'all' && all.value
      ? `“${STATUS[tab.value as ReviewTab].text}”里没有，其他状态里有 ${all.value} 单，点上面的“全部”查看`
      : filtered.value
        ? '没有符合条件的订单'
        : '没有要审的订单。只审还没发货、最近 3 天下的单'
  )
  const say = computed(() => {
    if (!got.value) return ''
    const { tabs: n, urgent } = got.value
    if (!n.decide && pulling.value.length)
      return `${pulling.value.join('、')}还在拉订单，拉到就审。`
    if (!n.decide)
      return n.waiting
        ? `没有等你决定的，${n.waiting} 单还在等价格。`
        : '都处理完了，没有等你决定的订单。'
    return `${n.decide} 单等你决定${urgent ? `，其中 ${urgent} 单 12 小时内要发货` : ''}。点开一单看依据。`
  })

  /* 定 */
  const busy = ref(false)
  const pickable = (o: Order) =>
    tab.value === 'pass' || tab.value === 'reject'
      ? canUndo(o).length > 0 || canDecide(o).length > 0
      : canDecide(o).length > 0
  const actions = computed(() => [
    ...(tab.value === 'pass' ? [] : [{ key: 'pass', label: '通过' }]),
    ...(tab.value === 'reject' ? [] : [{ key: 'reject', label: '建议拒绝' }]),
    { key: 'recheck', label: '重新采价格' },
    ...(tab.value === 'decide' || tab.value === 'waiting'
      ? []
      : [{ key: 'undo', label: '改回等你决定' }])
  ])
  /** 选了“筛选出的全部”时，没看过的那几页要再取一次 */
  const everyOne = async (pick: BulkPick<Order>) => {
    if (!pick.all) return pick.rows
    const rows: Order[] = []
    for (let n = 1; rows.length < 2000; n++) {
      const r = await getReview({ ...query.value, page: n, size: 200 })
      rows.push(...r.rows)
      if (r.rows.length < 200) break
    }
    return rows.filter((o) => !pick.except.includes(String(o.id)))
  }
  const bulk = async (key: string, pick: BulkPick<Order>) => {
    const rows = await everyOne(pick).catch(() => undefined)
    if (!rows) return ElMessage.error('没取到全部订单，再试一次')
    if (key === 'undo') undo(rows.flatMap(canUndo).map((l) => l.id))
    else if (key === 'recheck') recheck(rows.flatMap(canDecide).map((l) => l.id))
    else decide(key as Decision, rows)
  }
  const during = async (work: () => Promise<void>) => {
    busy.value = true
    try {
      await work()
      page.value?.clearSelection()
      await load()
    } catch {
      // 原因已经弹出来了
    } finally {
      busy.value = false
    }
  }
  const missed = (r: Done) => {
    if (!r.skipped.length) return
    const some = r.skipped.slice(0, 3).map((s) => `${s.po} ${s.why}`)
    ElMessage.warning(
      `${r.skipped.length} 个没改：${some.join('；')}${r.skipped.length > 3 ? '……' : ''}`
    )
  }
  const decide = async (to: Decision, list: Order[]) => {
    const ids = list.flatMap(canDecide).map((l) => l.id)
    if (!ids.length) return ElMessage.warning('选的都已经定过了，先改回等你决定')
    const name = DECISIONS[to]
    const risky = to === 'pass' ? list.filter((o) => (moneyOf(o).profit ?? -1) < 0).length : 0
    // 能撤销，所以一单一单定的时候不用再问；一次很多单，或者会亏的，问一下
    if (list.length > 1 || risky) {
      const what = list.length === 1 ? `${list[0].po} ` : `${list.length} 单`
      try {
        await ElMessageBox.confirm(
          `将把 ${what}标为“${name}”。只记录你的决定，不会取消沃尔玛订单，也不会下采购单。${
            risky ? `其中 ${risky} 单算不出利润或者会亏，请确认。` : ''
          }`,
          `确认${name}`,
          {
            confirmButtonText: `${name} ${list.length} 单`,
            cancelButtonText: '再看看',
            type: risky ? 'warning' : 'info'
          }
        )
      } catch {
        return
      }
    }
    const next = drawer.value ? got.value?.rows[position.value + 1] : undefined
    await during(async () => {
      const r = await decideLines({ lineIds: ids, decision: to }, newRequestId())
      missed(r)
      if (!r.done) return
      if (next && canDecide(next).length) show(next)
      else drawer.value = false
      doneWithUndo(
        list.length === 1 ? `${list[0].po} 已标为“${name}”` : `已把 ${list.length} 单标为“${name}”`,
        () => undo(ids)
      )
    })
  }
  const undo = (ids: number[]) => {
    if (!ids.length) return ElMessage.warning('选的都还没有人定过')
    return during(async () => {
      const r = await undoLines(ids, newRequestId())
      missed(r)
      drawer.value = false
      if (r.done) ElMessage.success('改回来了，按机审的结论放')
    })
  }
  const recheck = (ids: number[]) => {
    if (!ids.length) return ElMessage.warning('已经定过的不用再采，先改回等你决定')
    return during(async () => {
      const r = await recheckLines(ids, newRequestId())
      missed(r)
      drawer.value = false
      if (r.done) ElMessage.success('正在重新采，采到就重新审')
    })
  }
</script>

<style scoped lang="scss">
  .done {
    flex: 1;
    align-self: center;
  }
  .reason {
    white-space: normal;
  }
  .is-warn {
    color: var(--warn);
  }
</style>
