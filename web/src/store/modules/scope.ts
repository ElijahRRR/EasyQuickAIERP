/** 顶栏选的范围。超级用户能看全部团队，也能只看一个；成员固定是自己的团队 */
import { defineStore } from 'pinia'
import { useUserStore } from './user'

export const useScopeStore = defineStore(
  'scopeStore',
  () => {
    const user = useUserStore()
    /** null 是全部团队 */
    const picked = ref<number | null>(null)
    /** 要一个一个团队改的页面（例如搬砖规则），看全部时在页面上选的那个 */
    const working = ref<number | null>(null)

    const teams = computed(() => user.me?.teams ?? [])
    const has = (id: number | null) => teams.value.some((t) => t.id === id)
    const teamId = computed(() =>
      user.me?.superuser ? (has(picked.value) ? picked.value : null) : (user.me?.teamId ?? null)
    )
    const isAll = computed(() => !!user.me?.superuser && teamId.value === null)
    const workingId = computed(
      () => teamId.value ?? (has(working.value) ? working.value : (teams.value[0]?.id ?? null))
    )
    /** 能不能改店铺和规则：超级用户和团队管理员能，成员只能看 */
    const canEdit = computed(() => !!user.me && (user.me.superuser || user.me.role === 'admin'))
    const nameOf = (id: number | null) =>
      id === null ? '全部团队' : (teams.value.find((t) => t.id === id)?.name ?? '')

    return { picked, working, teams, teamId, isAll, workingId, canEdit, nameOf }
  },
  { persist: { key: 'scope', storage: localStorage, pick: ['picked', 'working'] } }
)
