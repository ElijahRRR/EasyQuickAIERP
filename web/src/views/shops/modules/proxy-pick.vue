<!-- 选怎么连沃尔玛：默认直连；要走代理就填完整，不会出现“只填了一半” -->
<template>
  <ElFormItem label="怎么连沃尔玛">
    <ElRadioGroup v-model="mode">
      <ElRadio value="direct">直连（默认）</ElRadio>
      <ElRadio value="saved" :disabled="!proxies.length">用已有的代理</ElRadio>
      <ElRadio value="new">加一个新代理</ElRadio>
    </ElRadioGroup>
    <p class="help">{{
      mode === 'direct'
        ? '不用填别的。以后要走代理，在店铺详情里随时能换。'
        : '选了代理就只走代理，连不上会停下来提醒你，不会改成直连。'
    }}</p>
  </ElFormItem>
  <ElFormItem v-if="mode === 'saved'" label="代理">
    <ElSelect v-model="id" placeholder="选一个代理">
      <ElOption
        v-for="p in proxies"
        :key="p.id"
        :value="p.id"
        :label="`${proxyText(p)}，${p.shops ? `${p.shops} 家店在用` : '没有店在用'}`"
      />
    </ElSelect>
  </ElFormItem>
  <div v-if="mode === 'new'" class="grid">
    <ElFormItem label="类型"
      ><ElSelect v-model="form.kind"
        ><ElOption value="http" label="HTTP" /><ElOption value="socks5" label="SOCKS5" /></ElSelect
    ></ElFormItem>
    <ElFormItem label="地址" required
      ><ElInput v-model="form.host" placeholder="203.0.113.20"
    /></ElFormItem>
    <ElFormItem label="端口" required :error="form.port && !port ? '填 1 到 65535 之间的数' : ''"
      ><ElInput v-model="form.port" placeholder="8080"
    /></ElFormItem>
    <ElFormItem label="账号（可不填）"><ElInput v-model="form.username" /></ElFormItem>
    <ElFormItem label="密码（可不填）" :error="half ? '账号和密码要一起填' : ''"
      ><ElInput v-model="form.password" type="password" autocomplete="new-password"
    /></ElFormItem>
  </div>
  <ElAlert v-if="warn" class="warn" type="warning" :closable="false" show-icon :title="warn" />
</template>

<script setup lang="ts">
  import type { Proxy, ProxyForm } from '@/api/shops'
  import { proxyText } from '../data'

  defineOptions({ name: 'ProxyPick' })
  const props = defineProps<{ proxies: Proxy[]; now: Proxy | null }>()
  /** undefined 是还没填好；null 是直连 */
  const model = defineModel<ProxyForm | null | undefined>({ required: true })
  // 接着登记时，上次选的代理还在
  const mode = ref<'saved' | 'new' | 'direct'>(props.now ? 'saved' : 'direct')
  const id = ref(props.now?.id)
  const form = reactive({ kind: 'http' as const, host: '', port: '', username: '', password: '' })
  const port = computed(() => {
    const n = Number(form.port)
    return Number.isInteger(n) && n >= 1 && n <= 65535 ? n : 0
  })
  const half = computed(() => !!form.username !== !!form.password)
  watchEffect(() => {
    if (mode.value === 'direct') model.value = null
    else if (mode.value === 'saved') model.value = id.value ? { id: id.value } : undefined
    else {
      const { kind, username, password } = form
      const host = form.host.trim()
      model.value =
        host && port.value && !half.value
          ? { kind, host, port: port.value, ...(username && { username, password }) }
          : undefined
    }
  })
  // 新代理存下以后，接着就是“已有的”
  watch(
    () => props.now?.id,
    (v) => {
      id.value = v
      mode.value = v ? 'saved' : 'direct'
    }
  )
  const warn = computed(() => {
    const p = props.proxies.find((x) => x.id === id.value)
    const others = p && mode.value === 'saved' && p.id !== props.now?.id ? p.shops : 0
    return others ? `有 ${others} 家店在用这个代理。几家店用同一个出口，有被关联的风险。` : ''
  })
</script>

<style scoped>
  .grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 0 12px;
  }
  .warn {
    margin-bottom: 14px;
  }
  .help {
    width: 100%;
    font-size: var(--text-sub);
    line-height: 18px;
    color: var(--muted);
  }
  @media (width <= 600px) {
    .grid {
      grid-template-columns: minmax(0, 1fr);
    }
  }
</style>
