/** 谁在用：登录状态、是哪个团队的、能不能改。登录凭证在 cookie 里，网页拿不到，也不存 */
import { defineStore } from 'pinia'
import { type Me } from '@/api/auth'
import { LanguageEnum } from '@/enums/appEnum'
import { router } from '@/router'
import { resetRouterState } from '@/router/guards/beforeEach'
import type { AppRouteRecord } from '@/types/router'
import { StorageConfig } from '@/utils/storage/storage-config'
import { useMenuStore } from './menu'
import { useWorktabStore } from './worktab'

export const useUserStore = defineStore(
  'userStore',
  () => {
    const language = ref(LanguageEnum.ZH)
    const isLogin = ref(false)
    const me = ref<Me | null>(null)
    const searchHistory = ref<AppRouteRecord[]>([])
    /** 菜单和按钮按这个显示。真正拦的是后台 */
    const info = computed(() => ({
      roles: me.value ? [me.value.superuser ? 'super' : (me.value.role ?? 'member')] : [],
      buttons: [] as string[]
    }))

    const setMe = (v: Me) => {
      me.value = v
      // 换了人登录，上一个人开着的标签页都关掉
      const last = localStorage.getItem(StorageConfig.LAST_USER_ID_KEY)
      if (last && last !== v.name) useWorktabStore().$patch({ opened: [], keepAliveExclude: [] })
      localStorage.setItem(StorageConfig.LAST_USER_ID_KEY, v.name)
    }
    const setLoginStatus = (v: boolean) => (isLogin.value = v)
    const setLanguage = (v: LanguageEnum) => (language.value = v)
    const setSearchHistory = (v: AppRouteRecord[]) => (searchHistory.value = v)

    /** 回到登录页，登录后还能回到现在这一页 */
    const logOut = () => {
      isLogin.value = false
      me.value = null
      useMenuStore().setHomePath('')
      resetRouterState(500)
      const now = router.currentRoute.value
      if (now.name !== 'Login')
        router.push({ name: 'Login', query: now.path === '/' ? {} : { redirect: now.fullPath } })
    }

    return {
      language,
      isLogin,
      me,
      info,
      searchHistory,
      setMe,
      setLoginStatus,
      setLanguage,
      setSearchHistory,
      logOut
    }
  },
  {
    persist: { key: 'user', storage: localStorage, pick: ['language', 'isLogin', 'searchHistory'] }
  }
)
