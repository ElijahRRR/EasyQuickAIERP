<!-- 店铺列表：哪家店要处理、为什么。系统里启用没有、连得上连不上，分两列，不合成一个 -->
<template>
  <ListPage
    :key="String(scope.isAll)"
    v-model:tab="tab"
    v-model:filter="filter"
    title="店铺列表"
    row-key="id"
    unit="家"
    hint="要处理的排在前面"
    placeholder="店铺名、卖家名称或 Partner ID"
    :tabs="tabs"
    :quick="QUICK"
    :columns="COLUMNS"
    :data="rows"
    :loading="loading"
    :error="error"
    :empty-text="shops.length ? '没有符合条件的店铺' : '还没有店铺'"
    :freshness="fresh"
    @open="look"
    @retry="load"
  >
    <template #summary>{{ say }}</template>
    <template #head
      ><ElButton v-if="scope.canEdit" type="primary" @click="router.push('/shops/add')"
        >登记店铺</ElButton
      ></template
    >
    <template #name="{ row }">
      <button type="button" class="cell-title">{{ row.name }}</button>
      <p class="cell-line"
        ><span>{{ row.sellerName }}</span
        ><span>{{ row.partnerId || '还没连上' }}</span></p
      >
    </template>
    <template #teamName="{ row }">{{ row.teamName }}</template>
    <template #todo="{ row }">
      <span :class="{ need: todoOf(row) }">{{ todoOf(row) || '不用处理' }}</span>
      <p v-if="row.status === 'draft' && scope.canEdit" class="cell-line"
        ><ElButton link type="primary" @click.stop="look(row)">接着登记</ElButton></p
      >
    </template>
    <template #status="{ row }"><StatusTag :status="statusOf(row)" /></template>
    <template #link="{ row }">
      <StatusTag :status="linkOf(row)" dot />
      <p class="cell-line">{{
        row.linkState === 'ok' || !row.linkNote ? when(row.linkCheckedAt) : row.linkNote
      }}</p>
    </template>
    <template #data="{ row }">
      <template v-if="row.status === 'draft'">启用后才拉</template>
      <template v-else>
        <span>在卖 {{ num(row.live) }}，订单 {{ num(row.orders) }}</span>
        <p class="cell-line">{{
          isPulling(row)
            ? '正在拉'
            : row.ordersSyncedTo
              ? `更新到 ${when(row.ordersSyncedTo)}`
              : '还没拉完过'
        }}</p>
      </template>
    </template>
    <template #plan="{ row }">
      <span>{{ planText(row) }}</span>
      <p class="cell-line">{{
        [...row.channels, ...modesOf(row).filter((m: string) => m !== '搬砖')].join('、')
      }}</p>
    </template>
  </ListPage>
</template>

<script setup lang="ts">
  import { getShops, type Shop } from '@/api/shops'
  import ListPage from '@/components/business/list-page/index.vue'
  import StatusTag from '@/components/business/status-tag/index.vue'
  import type { FilterItem, FilterModel } from '@/components/business/table-filter/types'
  import { usePoll } from '@/hooks/core/usePoll'
  import { useScopeStore } from '@/store/modules/scope'
  import { when } from '@/utils/when'
  import { isPulling, linkOf, modesOf, num, planText, statusOf, todoOf } from '../data'

  defineOptions({ name: 'ShopsList' })
  const router = useRouter()
  const scope = useScopeStore()
  const shops = ref<Shop[]>([])
  const loading = ref(true)
  const error = ref('')
  const load = async () => {
    const team = scope.teamId
    try {
      const got = await getShops(team, true)
      // 等的时候换了团队，旧的不要
      if (team !== scope.teamId) return
      shops.value = got
      error.value = ''
    } catch (e) {
      error.value = (e as Error).message
    } finally {
      loading.value = false
    }
  }
  onActivated(load)
  watch(
    () => scope.teamId,
    () => ((shops.value = []), (loading.value = true), load())
  )
  usePoll(load, () => shops.value.some(isPulling), 3000)

  const look = (s: Shop) =>
    router.push(
      s.status === 'draft' && scope.canEdit ? `/shops/add?id=${s.id}` : `/shops/detail?id=${s.id}`
    )
  const tab = ref('all')
  const filter = ref<FilterModel>({})
  const QUICK = computed<FilterItem[]>(() => [
    {
      key: 'plan',
      label: '搬砖规则',
      type: 'select',
      options: [...new Set(shops.value.map((s) => s.ruleName).filter((n) => n != null))].map(
        (n) => ({ label: n, value: n })
      )
    }
  ])
  const COLUMNS = computed(() => [
    { prop: 'name', label: '店铺', minWidth: 190 },
    ...(scope.isAll ? [{ prop: 'teamName', label: '团队', width: 110 }] : []),
    { prop: 'todo', label: '要做什么', minWidth: 200 },
    { prop: 'status', label: '系统里', width: 90 },
    { prop: 'link', label: '连接', minWidth: 190 },
    { prop: 'data', label: '商品和订单', minWidth: 190 },
    { prop: 'plan', label: '搬砖规则', width: 130 }
  ])
  const TEST: Record<string, (s: Shop) => boolean> = {
    all: () => true,
    todo: (s) => !!todoOf(s),
    on: (s) => s.status === 'active',
    off: (s) => s.status !== 'active'
  }
  const hit = computed(() =>
    shops.value.filter((s) => {
      const { keyword, plan } = filter.value as { keyword?: string; plan?: string[] }
      const text = `${s.name} ${s.sellerName} ${s.partnerId ?? ''}`.toLowerCase()
      return (
        (!keyword || text.includes(keyword.trim().toLowerCase())) &&
        (!plan?.length || plan.includes(s.ruleName ?? ''))
      )
    })
  )
  const count = (k: string) => hit.value.filter(TEST[k]).length
  const tabs = computed(() =>
    [
      ['all', '全部'],
      ['todo', '要处理'],
      ['on', '启用'],
      ['off', '没启用']
    ].map(([value, label]) => ({ value, label, count: count(value) }))
  )
  const rows = computed(() =>
    hit.value.filter(TEST[tab.value]).sort((a, b) => Number(!!todoOf(b)) - Number(!!todoOf(a)))
  )
  const say = computed(() => {
    if (loading.value) return ''
    if (!shops.value.length) return error.value ? '' : '还没有店铺，先登记一家。'
    const n = shops.value.filter(todoOf).length
    return n ? `${n} 家店要处理，其余正常。` : `${shops.value.length} 家店都正常。`
  })
  const fresh = computed(() => {
    const on = shops.value.filter((s) => s.status === 'active' && s.ordersSyncedTo)
    if (!on.length) return undefined
    const last = on.map((s) => s.ordersSyncedTo!).sort()
    return {
      at: when(last.at(-1)),
      every: '每 10 分钟拉一次订单',
      missing: on.filter((s) => s.ordersProblem).map((s) => s.name)
    }
  })
</script>

<style scoped>
  .need {
    color: var(--warn);
  }
</style>
