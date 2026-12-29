<!-- 数据有多新：什么时候更新的、多久一次、少了哪几家店。所有显示业务数据的页面都要有 -->
<template>
  <p class="fresh">
    <span
      >数据更新到 {{ at }}<template v-if="every">，{{ every }}</template></span
    >
    <span v-if="missing?.length" class="missing"
      ><i />{{ missing.join('、') }} 没更新，下面不含它{{
        missing.length > 1 ? '们' : ''
      }}的新数据</span
    >
  </p>
</template>

<script setup lang="ts">
  defineOptions({ name: 'FreshNote' })
  export interface Freshness {
    /** 最近一次成功更新的时间，例如 14:05 */
    at: string
    /** 多久更新一次，例如 每小时一次 */
    every?: string
    /** 这一轮没取到数据的店铺，必须点名 */
    missing?: string[]
  }
  defineProps<Freshness>()
</script>

<style scoped lang="scss">
  .fresh {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 16px;
    font-size: var(--text-sub);
    color: var(--muted);
  }
  .missing {
    display: inline-flex;
    align-items: center;
    color: var(--body);
  }
  i {
    width: 6px;
    height: 6px;
    margin-right: 7px;
    background: var(--warn);
    border-radius: 50%;
  }
</style>
