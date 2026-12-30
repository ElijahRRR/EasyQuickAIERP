import { isAxiosError } from 'axios'
import { ApiStatus } from './status'

/** 请求出错。message 可以直接给人看 */
export class HttpError extends Error {
  constructor(
    message: string,
    /** HTTP 状态；连不上是 0 */
    readonly status: number,
    /** 后台给的错误名，例如 name_taken */
    readonly code = '',
    /** 哪一格填错了 */
    readonly field?: string
  ) {
    super(message)
    this.name = 'HttpError'
  }
}

export const isHttpError = (e: unknown): e is HttpError => e instanceof HttpError

export function readError(e: unknown): HttpError {
  if (!isAxiosError(e)) return new HttpError('页面出错了，刷新再试', 0)
  if (!e.response)
    return new HttpError(
      e.code === 'ECONNABORTED'
        ? '等了太久没有回应，刷新看看有没有做成'
        : '连不上运营系统，看看它是不是还开着',
      0
    )
  const { status, data } = e.response
  const said = typeof data?.message === 'string' ? data.message : ''
  return new HttpError(
    said || (status === ApiStatus.notFound ? '没找到' : `运营系统出错了（${status}）`),
    status,
    data?.code,
    data?.field
  )
}
