<!-- 订单列表：所有店铺的订单，新的在前，默认看最近 30 天 -->
<template>
  <ListPage
    v-model:tab="tab"
    v-model:filter="filter"
    title="订单列表"
    row-key="id"
    unit="单"
    empty-text="没有符合条件的订单，可以把下单时间放宽"
    :tabs="tabs"
    :fields="[...FIELDS, { label: '运单号', value: 'tracking' }]"
    :quick="quick"
    :data="got?.rows ?? []"
    :total="got?.total ?? 0"
    :loading="loading"
    :error="error"
    :sum="sum"
    :columns="COLUMNS"
    :freshness="fresh"
    @open="show"
    @page="turn"
    @retry="load"
  >
    <template #summary
      ><template v-if="pulling.length"
        >{{ pulling.join('、') }}的历史订单还在拉，下面的数还会变多。</template
      ><template v-else>所有店铺的订单。</template
      ><template v-if="todo.orders"
        >{{ todo.orders }} 单等你决定，<RouterLink class="go" to="/orders/review"
          >去待审订单</RouterLink
        >。</template
      ></template
    >
    <template #image="{ row }"><ProductImage :src="mainOf(row).image" :size="40" /></template>
    <template #product="{ row }">
      <button type="button" class="cell-title" :title="titleOf(row)" @click.stop="show(row)">{{
        titleOf(row)
      }}</button>
      <p class="cell-line"
        ><span><CopyText :value="row.po" /></span><span>{{ row.shopName }}</span
        ><span>{{ piecesOf(row) }}</span></p
      >
    </template>
    <template #money="{ row }">
      <p class="cell-line is-main">{{ usd(moneyOf(row).price, '没读到') }}</p>
      <p v-if="refundOf(row)" class="cell-line">退了 {{ usd(refundOf(row)) }}</p>
    </template>
    <template #state="{ row }">
      <StatusTag :status="row.stage" />
      <p class="cell-line">{{ under(row) }}</p>
    </template>
    <template #ship="{ row }">
      <template v-if="shipped(row)">
        <p class="cell-line is-main">{{ shipped(row)!.carrier || '没写承运商' }}</p>
        <p class="cell-line"><CopyText :value="shipped(row)!.trackingNo!" /></p>
      </template>
      <p v-else class="cell-line">{{
        row.stage === 'cancelled'
          ? '不用发货'
          : row.shipBy
            ? leftText(hoursLeft(row))
            : '没有运单号'
      }}</p>
    </template>
    <template #time="{ row }">{{ when(row.orderedAt) }}</template>

    <OrderDrawer
      v-model="drawer"
      :order="current"
      :index="position"
      :total="position < 0 ? 0 : (got?.rows.length ?? 0)"
      @turn="(i) => got && show(got.rows[i])"
      @changed="load"
    >
      <template #footer>
        <ElButton
          v-if="current?.tab === 'decide'"
          type="primary"
          @click="router.push('/orders/review')"
          >去待审订单</ElButton
        >
        <ElButton v-else @click="drawer = false">关上</ElButton>
      </template>
    </OrderDrawer>
  </ListPage>
</template>

<script setup lang="ts">
  import { getOrders, type Order, type OrderPage, type Stage } from '@/api/orders'
  import CopyText from '@/components/business/copy-text/index.vue'
  import ListPage from '@/components/business/list-page/index.vue'
  import StatusTag from '@/components/business/status-tag/index.vue'
  import { STATUS } from '@/components/business/status-tag/statuses'
  import { useTodoStore } from '@/store/modules/todo'
  import { when } from '@/utils/when'
  import {
    FIELDS,
    hoursLeft,
    leftText,
    MACHINE,
    mainOf,
    moneyOf,
    piecesOf,
    titleOf,
    usd
  } from '../data'
  import OrderDrawer from '../modules/order-drawer.vue'
  import ProductImage from '../modules/product-image.vue'
  import { useOrders } from '../use-orders'

  defineOptions({ name: 'OrdersList' })
  const router = useRouter()
  const todo = useTodoStore()

  const COLUMNS = [
    { prop: 'image', label: '图', width: 60 },
    { prop: 'product', label: '订单和商品', minWidth: 290 },
    { prop: 'money', label: '售价', width: 120 },
    { prop: 'state', label: '订单状态', width: 150 },
    { prop: 'ship', label: '物流', width: 190 },
    { prop: 'time', label: '下单时间', width: 130 }
  ]
  const STAGES: Stage[] = ['toconfirm', 'toship', 'shipped', 'delivered', 'cancelled']

  const day = (ago: number) => {
    const d = new Date(Date.now() - ago * 86_400_000)
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
  }
  const {
    tab,
    filter,
    got,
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
  } = useOrders<OrderPage>({
    ask: getOrders,
    tab: 'all',
    // 记录越积越多，默认只取最近 30 天。条件显示在页面上，能去掉
    filter: { ordered: [day(29), day(0)] }
  })

  const tabs = computed(() => {
    const n = got.value?.tabs
    return [
      { value: 'all', label: '全部', count: STAGES.reduce((a, s) => a + (n?.[s] ?? 0), 0) },
      ...STAGES.map((s) => ({ value: s as string, label: STATUS[s].text, count: n?.[s] ?? 0 }))
    ]
  })
  // 合计跟着筛选变，没算进去的要写明
  const sum = computed(() => {
    if (!got.value) return undefined
    const { amount, cancelled, blank } = got.value
    const skipped = [cancelled && `已取消的 ${cancelled} 单`, blank && `没读到金额的 ${blank} 单`]
    const said = skipped.filter(Boolean).join('、')
    return {
      items: [{ label: '销售额', value: usd(amount) }],
      note: said && `没算：${said}`
    }
  })

  const refundOf = (o: Order) =>
    o.lines.reduce((n, l) => n + (l.refund == null ? 0 : Number(l.refund)), 0)
  const shipped = (o: Order) => o.lines.find((l) => l.trackingNo)
  const under = (o: Order) => {
    const l = mainOf(o)
    if (o.stage === 'cancelled') return l.cancelReason ?? ''
    if (!l.open) return ''
    if (l.decision) return `你定的：${l.decision === 'pass' ? '通过' : '建议拒绝'}`
    return l.machine ? MACHINE[l.machine] : '没有审'
  }
</script>

<style scoped>
  .go {
    color: var(--primary);
  }
</style>
