// 待审订单、订单列表共用的取数据：换条件、换团队、隔一会儿自己更新
import type { Order, OrderQuery } from '@/api/orders'
import { getShops, type Shop } from '@/api/shops'
import type { FilterModel } from '@/components/business/table-filter/types'
import { usePoll } from '@/hooks/core/usePoll'
import { useScopeStore } from '@/store/modules/scope'
import { freshOf, isPullingOrders } from '@/views/shops/data'
import { queryOf, quickOf } from './data'

export function useOrders<T extends { rows: Order[]; total: number }>(options: {
  ask: (q: OrderQuery) => Promise<T>
  tab: string
  filter?: FilterModel
  /** 有没有正在等的东西；有就 5 秒看一次，没有就一分钟一次 */
  waiting?: (got: T) => boolean
}) {
  const scope = useScopeStore()
  const tab = ref(options.tab)
  const filter = ref<FilterModel>(options.filter ?? {})
  const at = ref({ current: 1, size: 20 })
  const got = shallowRef<T>()
  const shops = ref<Shop[]>([])
  const loading = ref(true)
  const error = ref('')

  const query = computed<OrderQuery>(() => ({
    ...queryOf(filter.value, scope.teamId),
    tab: tab.value,
    page: at.value.current,
    size: at.value.size
  }))
  const load = async () => {
    const asked = query.value
    try {
      const r = await options.ask(asked)
      // 等的时候换了标签页或条件，旧的不要
      if (asked !== query.value) return
      got.value = r
      error.value = ''
    } catch (e) {
      if (asked === query.value) error.value = (e as Error).message
    } finally {
      if (asked === query.value) loading.value = false
    }
  }
  const loadShops = async () => {
    const team = scope.teamId
    const list = await getShops(team, true).catch(() => undefined)
    if (list && team === scope.teamId) shops.value = list
  }
  const both = () => Promise.all([load(), loadShops()])

  watch(query, () => ((loading.value = true), load()))
  watch([tab, filter], () => (at.value = { ...at.value, current: 1 }), { deep: true })

  // 点开一单
  const drawer = ref(false)
  const openId = ref<number>()
  const kept = shallowRef<Order>()
  // 定完以后这一单会离开这个标签页，窗口里先留着它，直到换下一单
  const current = computed(() => got.value?.rows.find((o) => o.id === openId.value) ?? kept.value)
  const position = computed(() => got.value?.rows.findIndex((o) => o.id === openId.value) ?? -1)
  const show = (o: Order) => {
    openId.value = o.id
    kept.value = o
    drawer.value = true
  }

  // 选的店不是新团队的，要去掉，不然什么都看不到
  watch(
    () => scope.teamId,
    () => {
      got.value = undefined
      drawer.value = false
      if (filter.value.shop) filter.value = { ...filter.value, shop: undefined }
      loadShops()
    }
  )

  /** 第一次拉历史订单还没拉完的店：订单还在变多 */
  const pulling = computed(() => shops.value.filter(isPullingOrders).map((s) => s.name))
  const busy = computed(
    () => !!pulling.value.length || (!!got.value && !!options.waiting?.(got.value))
  )
  onActivated(both)
  usePoll(both, () => busy.value, 5000)
  usePoll(both, () => !busy.value, 60_000)

  return {
    tab,
    filter,
    got,
    query,
    loading,
    error,
    load,
    turn: (p: { current: number; size: number }) => (at.value = p),
    quick: computed(() => quickOf(shops.value)),
    fresh: computed(() => freshOf(shops.value)),
    pulling,
    drawer,
    current,
    position,
    show
  }
}
