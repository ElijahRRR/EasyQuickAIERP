<!-- 看全部团队时，选现在改哪个团队的。只看一个团队时不显示 -->
<template>
  <span v-if="scope.isAll && scope.teams.length > 1" class="team-pick">
    <ElSegmented
      :model-value="scope.workingId ?? undefined"
      :options="scope.teams.map((t) => ({ label: t.name, value: t.id }))"
      :disabled="locked"
      aria-label="团队"
      @update:model-value="(v: number) => (scope.working = v)"
    />
    <small v-if="locked">先保存或放弃修改，再换团队</small>
  </span>
</template>

<script setup lang="ts">
  import { useScopeStore } from '@/store/modules/scope'

  defineOptions({ name: 'TeamPick' })
  defineProps<{ locked?: boolean }>()
  const scope = useScopeStore()
</script>

<style scoped>
  .team-pick {
    display: inline-flex;
    gap: 8px;
    align-items: center;
  }
  small {
    font-size: var(--text-sub);
    color: var(--warn);
  }
</style>
