/**
 * 有事在跑时，隔一会儿取一次最新的；没事就停。
 *
 * - 上一次没回来不发下一次，所以后台慢的时候不会越堆越多。
 * - 离开这一页、切到别的标签页，就不取；回来马上取一次。
 * - 没取到不报错，下次再试：页面上还是上一次的。
 */
export function usePoll(load: () => Promise<unknown>, busy: () => boolean, every = 2000) {
  let timer = 0
  let here = true
  let loading = false
  const stop = () => window.clearTimeout(timer)
  const plan = () => {
    stop()
    if (here && !document.hidden && busy()) timer = window.setTimeout(run, every)
  }
  const run = async () => {
    if (loading) return
    loading = true
    await load().catch(() => {})
    loading = false
    plan()
  }
  const back = () => (document.hidden ? stop() : here && busy() && run())
  watch(busy, plan)
  onMounted(() => (document.addEventListener('visibilitychange', back), plan()))
  onActivated(() => ((here = true), plan()))
  onDeactivated(() => ((here = false), stop()))
  onBeforeUnmount(() => {
    here = false
    stop()
    document.removeEventListener('visibilitychange', back)
  })
}
