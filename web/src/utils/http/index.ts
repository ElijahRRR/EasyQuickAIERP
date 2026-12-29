/**
 * 所有请求都从这里走。
 *
 * - 成功时直接返回接口给的内容，没有外面那一层 code、data。
 * - 出错时抛 HttpError，message 是能直接给人看的一句话，field 是哪一格填错了。
 * - 默认会把错误弹出来。页面自己写在表格或表单里的，传 quiet: true。
 * - 登录过期自动回登录页。
 */
import axios, { type AxiosRequestConfig } from 'axios'
import { useUserStore } from '@/store/modules/user'
import { HttpError, readError } from './error'
import { ApiStatus } from './status'

export interface RequestOptions {
  params?: Record<string, unknown>
  data?: unknown
  /** 错误由页面自己显示，不弹出来 */
  quiet?: boolean
  /** 最多等几毫秒。要等沃尔玛回话的，放宽一点 */
  timeout?: number
  /** 点一次按钮一个。网络断了重发时用同一个，后台只做一次 */
  requestId?: string
}

const client = axios.create({
  baseURL: import.meta.env.VITE_API_URL,
  timeout: 15000,
  // 几个值的写成 shop=1&shop=2，后台认这种
  paramsSerializer: { indexes: null }
})
let leaving = false

async function send<T>(method: string, url: string, o: RequestOptions = {}): Promise<T> {
  const config: AxiosRequestConfig = {
    method,
    url,
    params: o.params,
    data: o.data,
    ...(o.timeout && { timeout: o.timeout }),
    ...(o.requestId && { headers: { 'X-Request-Id': o.requestId } })
  }
  try {
    return (await client.request<T>(config)).data
  } catch (e) {
    const error = readError(e)
    if (error.status === ApiStatus.unauthorized && useUserStore().isLogin) expired()
    else if (!o.quiet) ElMessage.error(error.message)
    throw error
  }
}

/** 几个请求一起过期时，只提醒一次 */
function expired() {
  if (leaving) return
  leaving = true
  ElMessage.warning('登录过期了，请重新登录')
  useUserStore().logOut()
  setTimeout(() => (leaving = false), 3000)
}

export default {
  get: <T>(url: string, o?: RequestOptions) => send<T>('GET', url, o),
  post: <T = void>(url: string, o?: RequestOptions) => send<T>('POST', url, o),
  put: <T = void>(url: string, o?: RequestOptions) => send<T>('PUT', url, o),
  del: <T = void>(url: string, o?: RequestOptions) => send<T>('DELETE', url, o)
}

/** 点一次按钮生成一个。用局域网地址打开时浏览器不给 randomUUID，就自己拼 */
export const newRequestId = () =>
  crypto.randomUUID?.() ?? Array.from(crypto.getRandomValues(new Uint32Array(4))).join('-')

export { HttpError }
