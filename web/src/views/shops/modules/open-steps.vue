<!-- 开店进度：启用后第一次拉历史订单和在线商品，拉到哪了；没拉成，写明原因 -->
<template>
  <ElCard>
    <template #header
      ><div class="top"
        ><span>{{ first ? '第一次拉数据' : '正在拉数据' }}</span
        ><small>不用等在这里，离开也会接着拉</small></div
      ></template
    >
    <div v-for="i in items" :key="i.name" class="item">
      <div class="line"
        ><b>{{ i.name }}</b
        ><span :class="i.tone">{{ i.say }}</span></div
      >
      <ElProgress :percentage="i.pct" :status="i.status" :stroke-width="6" />
    </div>
  </ElCard>
</template>

<script setup lang="ts">
  import type { Run, Shop } from '@/api/shops'
  import { num } from '../data'

  defineOptions({ name: 'OpenSteps' })
  const props = defineProps<{ shop: Shop }>()
  const first = computed(() => !props.shop.ordersSyncedTo)
  const line = (name: string, r: Run | undefined, got: string, extra = '') => {
    const pct = !r
      ? 0
      : r.state === 'done'
        ? 100
        : r.total
          ? Math.min(99, Math.floor((r.done / r.total) * 100))
          : 0
    return {
      name,
      pct,
      status: r?.state === 'done' ? 'success' : r?.state === 'failed' ? 'exception' : undefined,
      tone: r?.state === 'failed' ? 'bad' : '',
      say: !r
        ? '还没开始'
        : r.state === 'queued'
          ? (r.reason ?? '排队中')
          : r.state === 'running'
            ? r.done
              ? `${got}${extra}`
              : '刚开始'
            : r.state === 'done'
              ? `拉完了，${got}`
              : (r.reason ?? '停下了')
    } as const
  }
  const n = (r: Run | undefined, k: string) => num(Number(r?.stats[k] ?? 0))
  const items = computed(() => {
    const { orders, listings } = props.shop.runs
    return [
      line('历史订单', orders, `${n(orders, 'orders')} 单`),
      line(
        '在线商品',
        listings,
        `${n(listings, 'goods')} 个`,
        listings?.stats.phase === '库存' ? '，正在读库存' : ''
      )
    ]
  })
</script>

<style scoped>
  .top {
    display: flex;
    flex-wrap: wrap;
    gap: 2px 12px;
    align-items: baseline;
  }
  small {
    font-size: var(--text-sub);
    font-weight: 400;
    color: var(--muted);
  }
  .item + .item {
    margin-top: 14px;
  }
  .line {
    display: flex;
    gap: 12px;
    justify-content: space-between;
    margin-bottom: 4px;
    font-size: var(--text-main);
  }
  .line b {
    font-weight: 500;
    color: var(--title);
  }
  .line span {
    color: var(--muted);
  }
  .line .bad {
    color: var(--bad);
  }
</style>
