// 店铺这几页共用的：把后台给的店铺写成人看的话，和经营规则的草稿
import type { HaulRule } from '@/api/rules'
import type { LinkState, PlanForm, Proxy, Shop, ShopMode } from '@/api/shops'
import type { Status } from '@/components/business/status-tag/statuses'
import { when } from '@/utils/when'
import {
  AMOUNTS,
  WALMART_MAX,
  amountText,
  badOf,
  bandsText,
  blank,
  copyBody,
  missOf,
  ownOf,
  toBody,
  type Body,
  type Ship
} from './plan'

/** 沃尔玛的五大类，加一个归不进去的。一家店最多选三类 */
export const CATS = [
  '服装鞋包',
  '电子、玩具、节日',
  '家居家具',
  '日用、美妆、母婴、宠物',
  '办公、运动、汽配、园艺',
  '其他'
]
/** 运营模式。跟卖和自建先记下来，功能以后做 */
export const MODES = ['搬砖', '跟卖', '自建'] as const
export type Mode = (typeof MODES)[number]

export const num = (n: number) => n.toLocaleString()
export const money = (n: number) =>
  `$${n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`

/* ── 状态 ───────────────────────────────── */
export const statusOf = (s: Shop): Status =>
  (({ draft: 'shopdraft', active: 'shopon', paused: 'shopoff', closed: 'shopclosed' }) as const)[
    s.status
  ]
const LINK: Record<LinkState, Status> = {
  untested: 'untested',
  ok: 'linked',
  key: 'keybad',
  proxy: 'linkdown',
  proxy_down: 'linkdown',
  network: 'linkdown'
}
export const linkOf = (s: Pick<Shop, 'linkState'>): Status => LINK[s.linkState]
export const proxyText = (p: Pick<Proxy, 'kind' | 'host' | 'port'> | null) =>
  p ? `${p.kind.toUpperCase()} ${p.host}:${p.port}` : '直连，不走代理'

const going = (state?: string) => state === 'queued' || state === 'running'
/** 正在拉历史订单或在线商品 */
/** 第一次拉历史订单还没拉完，订单还在变多 */
export const isPullingOrders = (s: Shop) => going(s.runs.orders?.state)
export const isPulling = (s: Shop) => going(s.runs.orders?.state) || going(s.runs.listings?.state)

/* ── 经营规则 ────────────────────────────── */
export const ruleOf = (rules: HaulRule[], id: number | null) => rules.find((r) => r.id === id)
export const modesOf = (s: Shop): Mode[] => [
  ...(s.channels.length ? ['搬砖' as const] : []),
  ...(s.modes.includes('follow') ? ['跟卖' as const] : []),
  ...(s.modes.includes('own') ? ['自建' as const] : [])
]
/** 这家店实际按什么做：那套规则，加上单独改的几项 */
export const bodyOf = (s: Shop, rules: HaulRule[]): Body => {
  const own = s.ruleOwn ?? {}
  const base = ruleOf(rules, s.ruleId)?.body
  return base || Object.keys(own).length ? toBody({ ...base, ...own }) : blank()
}
export const planText = (s: Shop) =>
  !s.modes.length ? '还没设' : !s.channels.length ? '没有搬砖' : (s.ruleName ?? '这家店单独一套')

/** 填一家店的经营规则时的草稿 */
export interface OperateForm {
  modes: Mode[]
  ships: Ship[]
  categories: string[]
  plan: number | null
  body: Body
  /** 存成模板时的名字；null 是不存 */
  saveAs: string | null
}
export const operateOf = (s: Shop | undefined, rules: HaulRule[]): OperateForm => ({
  modes: s ? modesOf(s) : [],
  ships: [...(s?.channels ?? [])],
  categories: [...(s?.categories ?? [])],
  plan: s?.ruleId ?? null,
  body: copyBody(s ? bodyOf(s, rules) : blank()),
  saveAs: null
})
/** 草稿里挡住保存的地方；没有就是空 */
export const operateBad = (f: OperateForm, rules: HaulRule[]) => {
  if (!f.modes.includes('搬砖')) return ''
  if (!f.ships.length) return '还没选 FBA 或 FBM'
  const miss = missOf(f.body, f.ships)
  if (miss.length) return `${miss.join('、')}还没填`
  if (f.saveAs != null) {
    const name = f.saveAs.trim()
    if (!name) return '模板还没起名字'
    if (rules.some((r) => r.name === name)) return '模板名字重复了'
  }
  return badOf(f.body, f.ships)
}
/** 交给后台的样子：和模板一样的不写，只记单独改的几项 */
export const planForm = (f: OperateForm, rules: HaulRule[]): PlanForm => {
  const haul = f.modes.includes('搬砖')
  const modes: ShopMode[] = [
    ...(haul ? f.ships.map((x) => (x === 'FBA' ? 'haul_fba' : 'haul_fbm') as ShopMode) : []),
    ...(f.modes.includes('跟卖') ? ['follow' as const] : []),
    ...(f.modes.includes('自建') ? ['own' as const] : [])
  ]
  const base = ruleOf(rules, f.plan)
  // 自己填的一套只存这家店卖的那种货，没勾的那种人没看到过，不替他存
  const body = base
    ? f.body
    : { ...f.body, bands: f.body.bands.filter((x) => f.ships.includes(x.channel)) }
  return {
    modes,
    categories: f.categories,
    ruleId: haul ? f.plan : null,
    own: haul ? ownOf(base && toBody(base.body), body) : {},
    ...(haul && f.saveAs?.trim() ? { saveAs: f.saveAs.trim() } : {})
  }
}
/** 一家店的经营规则写成一行行字，核对和店铺详情都用 */
export const operateText = (s: Shop, rules: HaulRule[]): [string, string][] => {
  const head: [string, string][] = [
    ['运营模式', modesOf(s).join('、') || '还没填'],
    ['运营大类目', s.categories.length ? s.categories.join('；') : '不限']
  ]
  if (!s.channels.length) return head
  const b = bodyOf(s, rules)
  const n = Object.keys(s.ruleOwn ?? {}).length
  return [
    ...head,
    ['搬砖卖哪种货', s.channels.join('、')],
    ['搬砖规则', `${planText(s)}${s.ruleId && n ? `，单独改了 ${n} 项` : ''}`],
    ['定价', `${s.channels.map((x) => bandsText(b, x)).join('；')}；其他 ${b.restRate}%`],
    ...AMOUNTS.map(
      (a) =>
        [
          a.label,
          b[a.key]
            ? amountText(a.key, b[a.key])
            : a.key === 'liveMax'
              ? `没填，按 ${num(WALMART_MAX)} 个`
              : ['gmv', 'orders'].includes(a.key)
                ? '没填'
                : '不限'
        ] as [string, string]
    ),
    ['价格维护', b.price ? '开，不一样就更新' : '关'],
    ['库存维护', b.stock ? `开，亚马逊少于 ${b.stockMin} 件改成 0` : '关']
  ]
}

/* ── 要人处理的 ──────────────────────────── */
/** 登记还差什么才能启用 */
export const missing = (s: Shop): string[] => [
  ...(!s.clientIdHint ? ['凭证'] : s.linkState === 'ok' ? [] : ['连接测试通过']),
  ...(s.linkState === 'ok' && !s.shipNode ? ['选一个仓库'] : [])
]
/** 要人处理的原因；没有就是空 */
export const todoOf = (s: Shop): string => {
  if (s.status === 'draft')
    return missing(s).length ? `登记还差：${missing(s).join('、')}` : '资料齐了，可以启用'
  if (s.status !== 'active') return ''
  if (s.linkState === 'key') return '换一份新的凭证'
  if (s.linkState !== 'ok')
    return s.proxy ? '看看代理是不是到期了，或者换一个' : '看看这台电脑的网络'
  const bad = [s.runs.orders, s.runs.listings].find((r) => r?.state === 'failed')
  if (bad) return `没拉完：${bad.reason}`
  if (s.ordersProblem) return `订单没更新：${s.ordersProblem}`
  return s.modes.length ? '' : '还没填经营规则'
}

/** 订单更新到几点、哪几家店没更新。显示订单的页面都用它 */
export const freshOf = (shops: Shop[]) => {
  const on = shops.filter((s) => s.status === 'active' && s.ordersSyncedTo)
  if (!on.length) return undefined
  const last = on.map((s) => s.ordersSyncedTo!).sort()
  return {
    at: when(last.at(-1)),
    every: '每 10 分钟拉一次订单',
    missing: on.filter((s) => s.ordersProblem).map((s) => s.name)
  }
}
