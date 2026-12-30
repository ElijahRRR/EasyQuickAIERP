<!-- 编号：点一下就复制。订单号、ASIN、ItemID、运单号都用它 -->
<template>
  <button type="button" class="copy" :title="`点一下复制 ${value}`" @click.stop="copy">
    <span v-if="label">{{ label }}&nbsp;</span>{{ value }}
  </button>
</template>

<script setup lang="ts">
  defineOptions({ name: 'CopyText' })
  const props = defineProps<{ value: string; label?: string }>()
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(props.value)
      ElMessage.success(`已复制 ${props.value}`)
    } catch {
      ElMessage.warning('浏览器不让复制，请手动选中')
    }
  }
</script>

<style scoped>
  .copy {
    padding: 0;
    font: inherit;
    color: inherit;
    cursor: copy;
    background: none;
    border: 0;
  }
  .copy:hover {
    color: var(--primary);
  }
</style>
