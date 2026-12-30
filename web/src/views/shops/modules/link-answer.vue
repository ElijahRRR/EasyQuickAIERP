<!-- 连接测试的结果：通了没有，不通是卡在哪、该怎么办 -->
<template>
  <p v-if="busy" class="say">正在连沃尔玛，一般几秒，慢的时候要一分钟。</p>
  <ElAlert v-else :type="ok ? 'success' : 'error'" :closable="false" show-icon>
    <template #title>{{ ok ? '连接通过' : note }}</template>
    <template v-if="!ok">{{ HOW[state] }}</template>
  </ElAlert>
</template>

<script setup lang="ts">
  import type { LinkState } from '@/api/shops'

  defineOptions({ name: 'LinkAnswer' })
  const props = defineProps<{ busy?: boolean; state: LinkState; note: string }>()
  const ok = computed(() => props.state === 'ok')
  const HOW: Record<LinkState, string> = {
    ok: '',
    untested: '',
    key: '到沃尔玛开发者后台核对 ClientId 和 ClientSecret，重新复制一遍。',
    proxy: '检查代理的地址、端口、账号和密码。',
    proxy_down: '代理没有回应。看看它是不是到期了，或者过一会儿再测。',
    network: '看看这台电脑的网络，过一会儿再测。'
  }
</script>

<style scoped>
  .say {
    font-size: var(--text-main);
    color: var(--muted);
  }
</style>
