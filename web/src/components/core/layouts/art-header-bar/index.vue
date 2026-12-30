<!-- 顶部栏：菜单按钮、面包屑、选团队、搜索、账号 -->
<template>
  <div class="w-full bg-[var(--default-bg-color)]">
    <div class="relative box-border flex-b h-12 leading-12 select-none">
      <div class="flex-c flex-1 min-w-0 leading-12" style="display: flex">
        <ArtIconButton
          v-if="isLeftMenu && shouldShowMenuButton"
          icon="ri:menu-2-fill"
          class="ml-3 max-sm:ml-[7px]"
          @click="settingStore.setMenuOpen(!menuOpen)"
        />
        <ArtIconButton
          v-if="shouldShowRefreshButton"
          icon="ri:refresh-line"
          class="!ml-3 refresh-btn max-sm:!hidden"
          @click="refresh()"
        />
        <ArtBreadcrumb v-if="shouldShowBreadcrumb && (isLeftMenu || isDualMenu)" />
        <ArtHorizontalMenu v-if="isTopMenu" :list="menuList" />
        <ArtMixedMenu v-if="isTopLeftMenu" :list="menuList" />
      </div>

      <div class="flex-c gap-2.5">
        <TeamSwitch />
        <div
          v-if="shouldShowGlobalSearch"
          class="flex-cb w-40 h-7.5 px-2.5 c-p border border-g-400 rounded-custom-sm max-md:!hidden"
          @click="mittBus.emit('openSearchDialog')"
        >
          <div class="flex-c">
            <ArtSvgIcon icon="ri:search-line" class="text-sm text-g-500" />
            <span class="ml-1 text-xs font-normal text-g-500">{{ $t('topBar.search.title') }}</span>
          </div>
          <div class="flex-c h-5 px-1.5 text-g-500/80 border border-g-400 rounded">
            <ArtSvgIcon v-if="isWindows" icon="vaadin:ctrl-a" class="text-sm" />
            <ArtSvgIcon v-else icon="ri:command-fill" class="text-xs" />
            <span class="ml-0.5 text-xs">k</span>
          </div>
        </div>
        <ArtUserMenu />
      </div>
    </div>
    <ArtWorkTab />
  </div>
</template>

<script setup lang="ts">
  import TeamSwitch from '@/components/business/team-switch/index.vue'
  import { MenuTypeEnum } from '@/enums/appEnum'
  import { useCommon } from '@/hooks/core/useCommon'
  import { useHeaderBar } from '@/hooks/core/useHeaderBar'
  import { useMenuStore } from '@/store/modules/menu'
  import { useSettingStore } from '@/store/modules/setting'
  import { mittBus } from '@/utils/sys'
  import ArtUserMenu from './widget/ArtUserMenu.vue'

  defineOptions({ name: 'ArtHeaderBar' })

  const isWindows = navigator.userAgent.includes('Windows')
  const settingStore = useSettingStore()
  const { menuOpen, menuType } = storeToRefs(settingStore)
  const { menuList } = storeToRefs(useMenuStore())
  const { refresh } = useCommon()
  const {
    shouldShowMenuButton,
    shouldShowRefreshButton,
    shouldShowBreadcrumb,
    shouldShowGlobalSearch
  } = useHeaderBar()

  const isLeftMenu = computed(() => menuType.value === MenuTypeEnum.LEFT)
  const isDualMenu = computed(() => menuType.value === MenuTypeEnum.DUAL_MENU)
  const isTopMenu = computed(() => menuType.value === MenuTypeEnum.TOP)
  const isTopLeftMenu = computed(() => menuType.value === MenuTypeEnum.TOP_LEFT)
</script>

<style lang="scss" scoped>
  @keyframes rotate180 {
    from {
      transform: rotate(0);
    }

    to {
      transform: rotate(180deg);
    }
  }

  .refresh-btn:hover :deep(.art-svg-icon) {
    animation: rotate180 0.5s;
  }
</style>
