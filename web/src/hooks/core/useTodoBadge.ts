/** 菜单上“待审订单”旁边的数字。每分钟取一次；待审订单页自己取到新的也会更新它 */
import { getReview } from '@/api/orders'
import { useMenuStore } from '@/store/modules/menu'
import { useScopeStore } from '@/store/modules/scope'
import { useTodoStore } from '@/store/modules/todo'
import { usePoll } from './usePoll'

export function useTodoBadge() {
  const menu = useMenuStore()
  const scope = useScopeStore()
  const todo = useTodoStore()
  const load = async () => {
    const team = scope.teamId
    const got = await getReview({ teamId: team ?? undefined, size: 1 })
    if (team === scope.teamId) todo.orders = got.tabs.decide
  }
  usePoll(load, () => true, 60_000)
  watch(
    () => scope.teamId,
    () => load().catch(() => {}),
    { immediate: true }
  )
  watchEffect(() => {
    const item = menu.menuList
      .flatMap((m) => m.children ?? [])
      .find((m) => m.name === 'OrdersReview')
    if (item) item.meta.showTextBadge = todo.orders ? String(todo.orders) : ''
  })
}
