<!-- 商品图。还没采到图的，放一个灰底的图标 -->
<template>
  <ElImage
    class="pic"
    :src="src || ''"
    :alt="alt"
    fit="contain"
    :style="{ width: `${size}px`, height: `${size}px` }"
  >
    <template #error><ArtSvgIcon icon="ri:image-line" /></template>
    <template #placeholder><span /></template>
  </ElImage>
</template>

<script setup lang="ts">
  defineOptions({ name: 'ProductImage' })
  defineProps<{ src: string | null; size: number; alt?: string }>()
</script>

<style scoped>
  .pic {
    display: flex;
    flex-shrink: 0;
    align-items: center;
    justify-content: center;
    font-size: 18px;
    color: var(--idle);
    background: var(--el-fill-color-light);
    border-radius: 8px;
  }
</style>
