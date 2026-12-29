import type { AppRouteRecord } from '@/types/router'

/**
 * 菜单和页面。做好一页加一页，没做的不放，免得点进去是空的。
 * 完整的菜单见 docs/plan 和《页面与菜单结构》。
 */
export const routeModules: AppRouteRecord[] = [
  {
    path: '/shops',
    name: 'Shops',
    component: '/index/index',
    meta: { title: '店铺', icon: 'ri:store-2-line' },
    children: [
      {
        path: 'list',
        name: 'ShopsList',
        component: '/shops/list',
        meta: { title: '店铺列表', keepAlive: true }
      },
      {
        path: 'rules',
        name: 'ShopsRules',
        component: '/shops/rules',
        meta: { title: '搬砖规则' }
      },
      // 从列表点进来，不在菜单里显示
      {
        path: 'add',
        name: 'ShopAdd',
        component: '/shops/add',
        meta: { title: '登记店铺', isHide: true, activePath: '/shops/list' }
      },
      {
        path: 'detail',
        name: 'ShopDetail',
        component: '/shops/detail',
        meta: { title: '店铺详情', isHide: true, activePath: '/shops/list' }
      },
      {
        path: 'settings',
        name: 'ShopSettings',
        component: '/shops/settings',
        meta: { title: '资料和经营规则', isHide: true, activePath: '/shops/list' }
      }
    ]
  }
]
