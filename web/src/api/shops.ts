/** 店铺和代理。类型照 server/api/shops.py，两边一起改 */
import http from '@/utils/http'
import type { RuleBody } from './rules'

/** 要等沃尔玛回话的，最多等一分半 */
const SLOW = 90_000

export type LinkState = 'untested' | 'ok' | 'key' | 'proxy' | 'proxy_down' | 'network'
export type HaulMode = 'haul_fba' | 'haul_fbm'
export type ShopMode = HaulMode | 'follow' | 'own'

/** 一次拉取的进度 */
export interface Run {
  id: number
  kind: string
  state: 'queued' | 'running' | 'done' | 'failed' | 'stopped'
  done: number
  /** 空是还不知道有多少 */
  total: number | null
  stats: Record<string, number | string>
  /** 没成的原因，可以直接给人看 */
  reason: string | null
  createdAt: string
  startedAt: string | null
  finishedAt: string | null
}
export interface Proxy {
  id: number
  kind: 'http' | 'socks5'
  host: string
  port: number
  username: string | null
  /** 几家店在用 */
  shops: number
}
export interface ShipNode {
  code: string
  name: string
  kind: string
  active: boolean
}
export interface Happened {
  at: string
  who: string
  what: string
}
export interface Shop {
  id: number
  teamId: number
  teamName: string
  platform: string
  name: string
  sellerName: string
  /** 登记到一半、启用、停用、解绑 */
  status: 'draft' | 'active' | 'paused' | 'closed'
  linkState: LinkState
  linkNote: string | null
  linkCheckedAt: string | null
  partnerId: string | null
  /** 只有头尾几位 */
  clientIdHint: string | null
  shipNode: string | null
  proxy: Proxy | null
  modes: ShopMode[]
  channels: ('FBA' | 'FBM')[]
  categories: string[]
  ruleId: number | null
  ruleName: string | null
  /** 这家店单独改的几项 */
  ruleOwn: Partial<RuleBody> | null
  enabledAt: string | null
  createdAt: string
  runs: { orders?: Run; listings?: Run; 'orders.check'?: Run }
  /** 在卖几个 */
  live: number
  /** 店里一共几个 */
  listed: number
  /** 不知道货源的几个 */
  unknown: number
  orders: number
  /** 订单拉到什么时候。空是还没拉完过 */
  ordersSyncedTo: string | null
  ordersProblem: string | null
}
export interface ShopDetail extends Shop {
  nodes: ShipNode[]
  history: Happened[]
}

/** 用存过的（只有 id），或者一个新的 */
export type ProxyForm =
  | { id: number }
  | {
      kind: Proxy['kind']
      host: string
      port: number
      username?: string
      password?: string
    }
/** 凭证空着就是沿用存过的；proxy 是 null 就是直连 */
export interface LinkForm {
  clientId?: string
  clientSecret?: string
  proxy: ProxyForm | null
}
export interface BasicForm {
  name: string
  sellerName: string
  shipNode?: string | null
}
export interface PlanForm {
  modes: ShopMode[]
  categories: string[]
  ruleId: number | null
  own: Partial<RuleBody>
  saveAs?: string
}
export interface LinkAnswer {
  ok: boolean
  state: LinkState
  note: string
  partnerId: string | null
  nodes: ShipNode[]
}

const at = (id: number) => `/api/shops/${id}`

export const getShops = (teamId: number | null, quiet = false) =>
  http.get<Shop[]>('/api/shops', { params: { teamId: teamId ?? undefined }, quiet })
export const getShop = (id: number, quiet = false) => http.get<ShopDetail>(at(id), { quiet })
export const createShop = (data: BasicForm & { teamId: number | null; link: LinkForm }) =>
  http.post<ShopDetail>('/api/shops', { data, quiet: true })
export const editShop = (id: number, data: BasicForm & { link?: LinkForm }) =>
  http.put<ShopDetail>(at(id), { data, quiet: true })
export const testLink = (id: number) =>
  http.post<LinkAnswer>(`${at(id)}/test-link`, { timeout: SLOW, quiet: true })
export const changeLink = (id: number, data: LinkForm) =>
  http.post<LinkAnswer>(`${at(id)}/link`, { data, timeout: SLOW, quiet: true })
export const setPlan = (id: number, data: PlanForm) =>
  http.put<ShopDetail>(`${at(id)}/plan`, { data })
export const enableShop = (id: number, requestId: string) =>
  http.post<ShopDetail>(`${at(id)}/enable`, { requestId, timeout: SLOW })
export const pullShop = (id: number) => http.post<ShopDetail>(`${at(id)}/pull`)
export const pauseShop = (id: number) => http.post<ShopDetail>(`${at(id)}/pause`)
export const resumeShop = (id: number) => http.post<ShopDetail>(`${at(id)}/resume`)
export const getProxies = (teamId: number | null) =>
  http.get<Proxy[]>('/api/proxies', { params: { teamId: teamId ?? undefined } })
