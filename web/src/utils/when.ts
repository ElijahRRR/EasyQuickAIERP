/** 时间写给人看：今天 10:50、昨天 17:40、12-20 10:12、2025-12-20 10:12。都按这台电脑的时区 */
export const when = (iso: string | Date | null | undefined): string => {
  if (!iso) return ''
  const d = new Date(iso)
  const pad = (n: number) => String(n).padStart(2, '0')
  const clock = `${pad(d.getHours())}:${pad(d.getMinutes())}`
  const now = new Date()
  const day = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime()
  const ago = Math.round((day(now) - day(d)) / 86_400_000)
  if (ago === 0) return `今天 ${clock}`
  if (ago === 1) return `昨天 ${clock}`
  const date = `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${clock}`
  return d.getFullYear() === now.getFullYear() ? date : `${d.getFullYear()}-${date}`
}
