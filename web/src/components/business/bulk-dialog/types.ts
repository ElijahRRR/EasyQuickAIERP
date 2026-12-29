/** 批量操作里的一条。预览和结果都用它 */
export interface BulkRow {
  id: string
  name: string
  /** 店铺、编号，帮人认出是哪一条 */
  sub?: string
  /** 现在是什么 */
  from?: string
  /** 会改成什么 */
  to?: string
  /** 改完会怎样，例如“每件赚 $3.20”。删除时写原因 */
  note?: string
  /** 要多看一眼的，例如“每件亏 $2.10”。有它就排在最前面 */
  warn?: string
  /** 做不了的原因。有它就自动跳过 */
  skip?: string
}

export interface BulkResult {
  /** done 核对过，真的生效了；submitted 交上去了，还没结果；failed 失败；skipped 没做 */
  status: 'done' | 'submitted' | 'failed' | 'skipped'
  message?: string
  /** 原样再做一次可能会成功，例如对方太忙。要先改内容才能成功的不要写 */
  redo?: boolean
}

/**
 * 真正去执行。每有一条出了结果就 report 一次，同一条可以先报“等结果”再报“成功”。
 * signal.aborted 变成 true 后，不要再提交新的；已经提交的撤不回来。
 */
export type BulkExecute = (
  rows: BulkRow[],
  report: (id: string, result: BulkResult) => void,
  signal: AbortSignal
) => Promise<void>

/** 勾选了哪些。all 是“筛选出的全部”，接口分页时 rows 里只有看过的几页，要把筛选条件和 except 传给后端 */
export interface BulkPick<T> {
  rows: T[]
  all: boolean
  /** 选了全部以后，又单独去掉的 */
  except: string[]
  count: number
}

/** 勾选后出现的按钮。第一个是蓝色，超过 3 个的收进“更多”，删除类永远在最右边 */
export interface BulkAction {
  key: string
  label: string
  danger?: boolean
}
