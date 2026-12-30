/** 一个筛选条件。每个表格页只写这份配置，长相和操作由组件统一。 */
export interface FilterItem {
  key: string
  label: string
  /** select 可多选；single 单选；range 数字从几到几；daterange 日期从哪天到哪天 */
  type: 'select' | 'single' | 'range' | 'daterange'
  options?: { label: string; value: string }[]
  /** 数字单位，写在已选条件里，例如 $、磅 */
  unit?: string
}

export type NumberRange = [number | undefined, number | undefined]

export interface FilterModel {
  keyword?: string
  /** 搜哪个字段，空表示全部 */
  field?: string
  [key: string]: unknown
}

/** 从小到大排好：用户填反了也照样能筛 */
export const sorted = ([a, b]: NumberRange): NumberRange =>
  a != null && b != null && a > b ? [b, a] : [a, b]

export const isActive = (v: unknown) =>
  Array.isArray(v) ? v.some((x) => x != null && x !== '') : v != null && v !== ''

const withUnit = (n: number, unit = '') => (unit === '$' ? `$${n}` : `${n}${unit && ` ${unit}`}`)

/** 把一个条件写成人能看懂的一句话 */
export function describe(item: FilterItem, value: any): string {
  const name = (v: string) => item.options?.find((o) => o.value === v)?.label ?? v
  if (item.type === 'select')
    return value.length > 2 ? `${name(value[0])} 等 ${value.length} 项` : value.map(name).join('、')
  if (item.type === 'single') return name(value)
  if (item.type === 'daterange')
    return value[0] === value[1] ? value[0] : `${value[0]} 到 ${value[1]}`
  const [min, max] = sorted(value)
  if (min == null) return `不超过 ${withUnit(max!, item.unit)}`
  if (max == null) return `至少 ${withUnit(min, item.unit)}`
  return `${withUnit(min, item.unit)} 到 ${withUnit(max, item.unit)}`
}

export const inRange = (n: number | null, range?: NumberRange) => {
  if (!isActive(range)) return true
  if (n == null) return false
  const [min, max] = sorted(range!)
  return (min == null || n >= min) && (max == null || n <= max)
}

/** 一次粘贴多个编号时拆开；普通文字（包括带空格的标题）返回 null */
export const splitCodes = (keyword: string) => {
  const parts = keyword.split(/[\s,，、;；]+/).filter(Boolean)
  return parts.length > 1 && parts.every((p) => /^(?=.*\d)[A-Za-z0-9-]{6,}$/.test(p)) ? parts : null
}
