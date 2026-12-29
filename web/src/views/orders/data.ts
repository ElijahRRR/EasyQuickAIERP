// 订单几页共用的：钱怎么算、怎么写，筛选条件怎么交给后台
import type { Decision, Order, OrderLine, OrderQuery } from '@/api/orders'
import type { Status } from '@/components/business/status-tag/statuses'
import type { FilterItem, FilterModel } from '@/components/business/table-filter/types'

/** 沃尔玛抽的佣金，先都按 10% 估。以后对账会用真的 */
const COMMISSION = 0.1

export const usd = (n: number | string | null | undefined, blank = '算不出') => {
  if (n == null || n === '') return blank
  const v = Number(n)
  return `${v < 0 ? '-' : ''}$${Math.abs(v).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}
/** 加起来。有一个不知道，合计就不知道，不当成 0 */
const total = (list: (string | null | undefined)[]) =>
  list.length && list.every((v) => v != null) ? list.reduce((n, v) => n + Number(v), 0) : null
const alive = (o: Order) => o.lines.filter((l) => l.status !== 'Cancelled')

/** 一单的钱。几个商品的加在一起 */
export const moneyOf = (o: Order) => {
  const lines = alive(o)
  const price = total(lines.map((l) => l.amount))
  const cost = total(lines.map((l) => l.basis?.cost))
  const cap = total(lines.map((l) => l.basis?.cap))
  return { price, cost, cap, profit: profitOf(price, cost) }
}
export const profitOf = (price: number | null, cost: number | null) =>
  price == null || cost == null ? null : price * (1 - COMMISSION) - cost
export const toneOf = (n: number | null) => (n == null ? 'muted' : n < 0 ? 'bad' : 'good')

/** 列表里写哪一个商品：先写要你管的那个 */
export const mainOf = (o: Order): OrderLine =>
  o.lines.find((l) => l.open && l.tab === o.tab) ?? o.lines[0]
export const titleOf = (o: Order) => {
  const first = mainOf(o)
  const name = first.title || first.sku
  return o.lines.length > 1 ? `${name}，等 ${o.lines.length} 个商品` : name
}
export const piecesOf = (o: Order) => {
  const n = alive(o).map((l) => l.qty)
  return n.every((q) => q != null) ? `${n.reduce<number>((a, q) => a + q!, 0)} 件` : '件数没读到'
}
/** 还能定的、已经定过的行 */
export const canDecide = (o: Order) => o.lines.filter((l) => l.open && !l.decision)
export const canUndo = (o: Order) => o.lines.filter((l) => l.open && l.decision)

export const machineOf = (l: OrderLine): Status =>
  l.machine === 'unsure' ? 'decide' : (l.machine ?? 'skipped')
export const MACHINE: Record<string, string> = {
  waiting: '还在等价格',
  pass: '机审通过',
  reject: '机审建议拒绝',
  unsure: '机审拿不准'
}
export const DECISIONS: Record<Decision, string> = { pass: '通过', reject: '建议拒绝' }

/** 离最晚发货还有多久 */
export const hoursLeft = (o: Order) =>
  o.shipBy ? (new Date(o.shipBy).getTime() - Date.now()) / 3_600_000 : null
export const leftText = (h: number | null) => {
  if (h == null) return '没给发货时间'
  if (h < 0) return `超了 ${Math.max(1, Math.round(-h))} 小时没发货`
  if (h < 1) return '不到 1 小时'
  return h < 24
    ? `剩 ${Math.floor(h)} 小时发货`
    : `剩 ${Math.floor(h / 24)} 天 ${Math.floor(h % 24)} 小时发货`
}

/** 机审的原因，归成几类来筛。代码照 server/modules/orders/judge.py */
export const REASONS: Record<string, string> = {
  title: '两边标题不像',
  no_source: '不知道货源',
  no_supplier: '没有采购方接',
  no_shipping: '没采到运费',
  missing: '没采全',
  no_offer: '亚马逊现在没人卖',
  not_got: '3 天都没采到',
  no_zip: '邮编不完整',
  no_amount: '没有金额或数量',
  over_cap: '成本超过限价',
  slow: '送得太慢',
  dead: '亚马逊没有这个商品',
  zip_blocked: '黑名单邮编',
  ok: '都合格'
}

export const FIELDS = [
  { label: '订单号', value: 'po' },
  { label: '标题', value: 'title' },
  { label: 'SKU', value: 'sku' },
  { label: 'ASIN', value: 'asin' }
]
export const LEFT: FilterItem = {
  key: 'left',
  label: '剩余发货',
  type: 'single',
  options: [
    { label: '12 小时内', value: '12' },
    { label: '24 小时内', value: '24' },
    { label: '2 天内', value: '48' }
  ]
}
export const quickOf = (shops: { id: number; name: string }[]): FilterItem[] => [
  {
    key: 'shop',
    label: '店铺',
    type: 'select',
    options: shops.map((s) => ({ label: s.name, value: String(s.id) }))
  },
  { key: 'ordered', label: '下单时间', type: 'daterange' }
]
/** 页面上的筛选条件换成接口要的 */
export const queryOf = (f: FilterModel, teamId: number | null): OrderQuery => {
  const [from, to] = (f.ordered as string[] | undefined) ?? []
  const list = (k: string) =>
    (f[k] as string[] | undefined)?.length ? (f[k] as string[]) : undefined
  return {
    teamId: teamId ?? undefined,
    shop: list('shop'),
    code: list('code'),
    keyword: f.keyword?.trim() || undefined,
    findIn: f.field || undefined,
    from: from || undefined,
    to: to || undefined,
    left: (f.left as string) || undefined
  }
}
