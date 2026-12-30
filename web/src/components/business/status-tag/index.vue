<!-- 状态标签：只传状态名，颜色自动决定。dot 是小圆点写法，用在一行里不抢眼的位置 -->
<template>
  <span v-if="dot" class="status-dot"><i :class="s.tone" />{{ label || s.text }}</span>
  <ElTag v-else :type="s.tone">{{ label || s.text }}</ElTag>
</template>

<script setup lang="ts">
  import { STATUS, type Status } from './statuses'

  defineOptions({ name: 'StatusTag' })

  const props = defineProps<{ status: Status; label?: string; dot?: boolean }>()
  const s = computed(() => STATUS[props.status])
</script>

<style scoped lang="scss">
  .status-dot {
    display: inline-flex;
    align-items: center;
  }
  i {
    width: 6px;
    height: 6px;
    margin-right: 7px;
    border-radius: 50%;
  }
  i.success {
    background: var(--ok);
  }
  i.primary {
    background: var(--primary);
  }
  i.warning {
    background: var(--warn);
  }
  i.danger {
    background: var(--bad);
  }
  i.info {
    background: var(--idle);
  }
</style>
