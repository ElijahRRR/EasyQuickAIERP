<!-- 顶栏上选范围。超级用户能看全部团队；成员只有自己的团队，只写名字 -->
<template>
  <span v-if="!me?.superuser" class="mine">{{ scope.nameOf(scope.teamId) }}</span>
  <ElDropdown v-else-if="scope.teams.length > 1" trigger="click" @command="change">
    <button type="button" class="team">
      <span>{{ scope.nameOf(scope.teamId) }}</span>
      <ElIcon><ArrowDown /></ElIcon>
    </button>
    <template #dropdown>
      <ElDropdownMenu>
        <ElDropdownItem :command="0" :disabled="scope.isAll"
          >全部团队<small>{{ scope.teams.length }} 个</small></ElDropdownItem
        >
        <ElDropdownItem
          v-for="t in scope.teams"
          :key="t.id"
          :command="t.id"
          :disabled="t.id === scope.teamId"
          >{{ t.name }}</ElDropdownItem
        >
      </ElDropdownMenu>
    </template>
  </ElDropdown>
</template>

<script setup lang="ts">
  import { ArrowDown } from '@element-plus/icons-vue'
  import { useScopeStore } from '@/store/modules/scope'
  import { useUserStore } from '@/store/modules/user'

  defineOptions({ name: 'TeamSwitch' })
  const scope = useScopeStore()
  const { me } = storeToRefs(useUserStore())
  const router = useRouter()
  /** 正开着的那家店不一定在新的范围里，回到列表；列表页自己会重新取 */
  const change = async (id: number) => {
    const { activePath } = router.currentRoute.value.meta as { activePath?: string }
    if (activePath) await router.push(activePath)
    scope.picked = id || null
  }
</script>

<style scoped lang="scss">
  .team {
    display: flex;
    gap: 6px;
    align-items: center;
    height: 30px;
    padding: 0 10px;
    font-size: var(--text-main);
    line-height: 1;
    color: var(--title);
    white-space: nowrap;
    background: var(--card);
    border: 1px solid var(--control-line);
    border-radius: var(--radius-button);
  }
  .mine {
    font-size: var(--text-main);
    color: var(--muted);
    white-space: nowrap;
  }
  small {
    margin-left: 8px;
    font-size: var(--text-sub);
    color: var(--muted);
  }
</style>
