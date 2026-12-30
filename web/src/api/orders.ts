/** 订单、待审、审核设置。类型照 server/api/orders.py，两边一起改 */
import http from '@/utils/http'
import type { Happened } from './shops'

export type ReviewTab = 'decide' | 'waiting' | 'reject' | 'pass'
export type Stage = 'toconfirm' | 'toship' | 'shipped' | 'delivered' | 'cancelled'
export type Decision = 'pass' | 'reject'

/** 机审按哪些数算的。金额是文字，免得小数算错；没采到的是空 */
export interface Basis {
  cap?: string | null
  cost?: string
  landed?: string | null
  price?: string | null
  shipping?: string | null
  days?: number | null
  channel?: string | null
  seller?: string | null
  supplier?: string
  rate?: string
  similarity?: string | null
  amazonTitle?: string | null
}
export interface OrderLine {
  id: number
  lineNo: string
  sku: string
  asin: string | null
  title: string | null
  image: string | null
  qty: number | null
  amount: string | null
  shipping: string | null
  refund: string | null
  status: string | null
  cancelReason: string | null
  carrier: string | null
  trackingNo: string | null
  trackingUrl: string | null
  shippedAt: string | null
  /** 还没发货、没取消，能定 */
  open: boolean
  tab: ReviewTab | null
  machine: 'waiting' | 'pass' | 'reject' | 'unsure' | null
  code: string | null
  reason: string | null
  basis: Basis | null
  offerSeenAt: string | null
  auditedAt: string | null
  decision: Decision | null
  decidedBy: string | null
  decidedAt: string | null
  note: string | null
  /** 你定过以后机审的说法变了 */
  changed: string | null
}
export interface Order {
  id: number
  teamId: number
  shopId: number
  shopName: string
  po: string
  customerOrderNo: string | null
  orderedAt: string
  shipBy: string | null
  deliverBy: string | null
  city: string | null
  state: string | null
  zip: string | null
  tab: ReviewTab | null
  stage: Stage
  lines: OrderLine[]
}
export interface OrderDetail extends Order {
  to: Record<
    'name' | 'phone' | 'address1' | 'address2' | 'city' | 'state' | 'zip' | 'country',
    string | null
  >
  history: Happened[]
}
export interface ReviewPage {
  rows: Order[]
  total: number
  tabs: Record<ReviewTab, number>
  /** 等你决定的里面，12 小时内要发货的 */
  urgent: number
}
export interface OrderPage {
  rows: Order[]
  total: number
  tabs: Record<Stage, number>
  amount: string
  cancelled: number
  blank: number
}
export type OrderQuery = {
  teamId?: number
  tab?: string
  shop?: string[]
  keyword?: string
  findIn?: string
  from?: string
  to?: string
  code?: string[]
  left?: string
  page?: number
  size?: number
}
export interface Done {
  done: number
  skipped: { lineId: number; po: string; why: string }[]
}

export const getReview = (params: OrderQuery) =>
  http.get<ReviewPage>('/api/orders/review', { params, quiet: true })
export const getOrders = (params: OrderQuery) =>
  http.get<OrderPage>('/api/orders', { params, quiet: true })
export const getOrder = (id: number) => http.get<OrderDetail>(`/api/orders/${id}`, { quiet: true })
export const decideLines = (
  data: { lineIds: number[]; decision: Decision; note?: string },
  requestId: string
) => http.post<Done>('/api/orders/decide', { data, requestId })
export const undoLines = (lineIds: number[], requestId: string) =>
  http.post<Done>('/api/orders/undo', { data: { lineIds }, requestId })
export const recheckLines = (lineIds: number[], requestId: string) =>
  http.post<Done>('/api/orders/recheck', { data: { lineIds }, requestId })
export const setSource = (lineId: number, asin: string) =>
  http.put(`/api/order-lines/${lineId}/source`, { data: { asin }, quiet: true })

export interface Supplier {
  name: string
  channel: 'FBA' | 'FBM'
  from: string
  /** 空是不封顶 */
  to: string | null
  rate: string
  on: boolean
}
export interface OrderRules {
  suppliers: Supplier[]
  zips: string[]
  capRate: string
  taxRate: string
  maxDays: number
  minSimilarity: string
}
export interface OrderRulesPage {
  teamId: number
  /** 0 是还没设置过 */
  version: number
  body: OrderRules
  history: Happened[]
}
export const getOrderRules = (teamId: number | null) =>
  http.get<OrderRulesPage>('/api/order-rules', { params: { teamId: teamId ?? undefined } })
export const saveOrderRules = (data: {
  teamId: number | null
  body: OrderRules
  version: number
}) => http.put('/api/order-rules', { data })
