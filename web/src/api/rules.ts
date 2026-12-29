/** 搬砖规则。类型照 server/modules/rules/rules.py，两边一起改 */
import http from '@/utils/http'
import type { Happened } from './shops'

/** 金额用字符串，免得小数算错 */
export interface RuleBand {
  channel: 'FBA' | 'FBM'
  from: string
  to: string | null
  rate: number
}
/** 数量空着是没填：配送时长必填，其余没填就是不限 */
export interface RuleBody {
  bands: RuleBand[]
  days: number | null
  stockMax: number | null
  liveMax: number | null
  listMax: number | null
  offMax: number | null
  gmv: string | null
  orders: number | null
  restRate: number
  stockMin: number
  oosDays: number
  price: boolean
  stock: boolean
  oosDelete: boolean
  autoDelete: boolean
  offPlan: boolean
  weekly: boolean
  scope: boolean
  brandOnly: boolean
  itemOnly: boolean
  review: boolean
}
export interface HaulRule {
  id: number
  teamId: number
  name: string
  body: RuleBody
  /** 保存时带上，别人先改过就不让存 */
  version: number
  updatedAt: string
  /** 几家店在用 */
  shops: number
}

export const getRules = (teamId: number | null) =>
  http.get<HaulRule[]>('/api/haul-rules', { params: { teamId: teamId ?? undefined } })
export const createRule = (data: { teamId: number | null; name: string; body: RuleBody }) =>
  http.post<{ id: number }>('/api/haul-rules', { data })
export const saveRule = (id: number, data: { name: string; body: RuleBody; version: number }) =>
  http.put(`/api/haul-rules/${id}`, { data })
export const removeRule = (id: number) => http.del(`/api/haul-rules/${id}`)
export const getRuleHistory = (id: number) => http.get<Happened[]>(`/api/haul-rules/${id}/history`)
