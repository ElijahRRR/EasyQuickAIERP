<!-- 更换代理或凭证：点一下就先测新的，测通了才换；没测通，还是用原来的 -->
<template>
  <ElDrawer
    v-model="open"
    header-class="mb-0!"
    size="min(520px, 100%)"
    :title="kind === 'proxy' ? `更换${shop.name}的代理` : `更换${shop.name}的凭证`"
    :before-close="(done) => busy || done()"
  >
    <ElForm :key="`${kind}${open}`" label-position="top" :disabled="busy" @submit.prevent>
      <ElDescriptions :column="1" border label-width="110">
        <ElDescriptionsItem label="现在用的">{{
          kind === 'proxy' ? proxyText(shop.proxy) : `ClientId ${shop.clientIdHint}`
        }}</ElDescriptionsItem>
        <ElDescriptionsItem label="现在的情况"
          ><StatusTag :status="linkOf(shop)" dot />
          {{ shop.linkState === 'ok' ? '' : shop.linkNote }}</ElDescriptionsItem
        >
      </ElDescriptions>
      <div class="new">
        <ProxyPick v-if="kind === 'proxy'" v-model="proxy" :proxies="proxies" :now="shop.proxy" />
        <template v-else>
          <ElFormItem label="新的 ClientId" required
            ><ElInput v-model="clientId" autocomplete="off"
          /></ElFormItem>
          <ElFormItem label="新的 ClientSecret" required
            ><ElInput v-model="secret" type="password" autocomplete="new-password"
          /></ElFormItem>
        </template>
      </div>
      <LinkAnswer
        v-if="busy || answer"
        :busy="busy"
        :state="answer?.state ?? 'network'"
        :note="answer?.note ?? ''"
      />
      <p v-if="answer" class="help">没有换，这家店还在用原来的。</p>
      <p v-else class="help"
        >测试通过才会换上。换上以后，正在跑的任务用原来的跑完，下一个任务开始用新的。连不上时不会改成直连。</p
      >
    </ElForm>
    <template #footer>
      <ElButton :disabled="busy" @click="open = false">不换了</ElButton>
      <ElButton type="primary" :disabled="!ready" :loading="busy" @click="swap"
        >测试并换上</ElButton
      >
    </template>
  </ElDrawer>
</template>

<script setup lang="ts">
  import {
    changeLink,
    getProxies,
    type LinkAnswer as Answer,
    type Proxy,
    type ProxyForm,
    type Shop
  } from '@/api/shops'
  import StatusTag from '@/components/business/status-tag/index.vue'
  import { linkOf, proxyText } from '../data'
  import LinkAnswer from './link-answer.vue'
  import ProxyPick from './proxy-pick.vue'

  defineOptions({ name: 'ChangeLink' })
  const props = defineProps<{ shop: Shop; kind: 'proxy' | 'key' }>()
  const emit = defineEmits<{ changed: [] }>()
  const open = defineModel<boolean>({ required: true })
  const proxies = ref<Proxy[]>([])
  const proxy = ref<ProxyForm | null>()
  const clientId = ref('')
  const secret = ref('')
  const busy = ref(false)
  const answer = ref<Pick<Answer, 'state' | 'note'>>()
  watch(open, async (v) => {
    clientId.value = secret.value = ''
    answer.value = undefined
    if (v) proxies.value = await getProxies(props.shop.teamId)
  })
  watch([clientId, secret, proxy], () => (answer.value = undefined))
  /** 和现在用的不一样，而且填完整了 */
  const ready = computed(() => {
    if (props.kind === 'key') return !!(clientId.value.trim() && secret.value)
    const p = proxy.value
    if (p === undefined) return false
    return (p && 'id' in p ? p.id : p) !== (props.shop.proxy?.id ?? null)
  })
  const swap = async () => {
    busy.value = true
    answer.value = undefined
    const now = props.shop.proxy
    try {
      const got = await changeLink(
        props.shop.id,
        props.kind === 'proxy'
          ? { proxy: proxy.value ?? null }
          : // 只换凭证，代理照原来的
            {
              clientId: clientId.value.trim(),
              clientSecret: secret.value,
              proxy: now && { id: now.id }
            }
      )
      if (!got.ok) return (answer.value = got)
      ElMessage.success('测试通过，已换好')
      open.value = false
      emit('changed')
    } catch (e) {
      answer.value = { state: 'untested', note: (e as Error).message }
    } finally {
      busy.value = false
    }
  }
</script>

<style scoped>
  .new {
    margin-top: 16px;
  }
  .help {
    margin-top: 12px;
    font-size: var(--text-sub);
    line-height: 18px;
    color: var(--muted);
  }
</style>
