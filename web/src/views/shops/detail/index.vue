<!-- 店铺详情：拉数据的进度、连接、经营规则、操作记录都在这一页 -->
<template>
  <DetailPage v-if="s" :title="s.name">
    <template #status><StatusTag :status="statusOf(s)" /></template>
    <template #meta
      ><span>沃尔玛</span
      ><span v-if="s.partnerId"><CopyText label="Partner ID" :value="s.partnerId" /></span
      ><span>卖家名称 {{ s.sellerName }}</span
      ><span>{{ s.teamName }}</span></template
    >
    <template v-if="scope.canEdit" #actions>
      <ElButton v-if="s.status === 'active' && !isPulling(s)" :loading="busy" @click="pull"
        >现在拉一次</ElButton
      >
      <ElButton v-if="s.status === 'active'" :disabled="busy" @click="pause">停用</ElButton>
      <ElButton v-if="s.status === 'paused'" type="primary" :loading="busy" @click="resume"
        >重新启用</ElButton
      >
      <ElButton
        v-if="s.status === 'draft'"
        type="primary"
        @click="router.push(`/shops/add?id=${s.id}`)"
        >接着登记</ElButton
      >
    </template>

    <ElAlert
      v-if="todoOf(s)"
      :type="s.linkState === 'ok' ? 'warning' : 'error'"
      :closable="false"
      show-icon
      :title="todoOf(s)"
    />
    <OpenSteps v-if="showPull" :shop="s" />
    <KeyNumbers v-if="s.status !== 'draft'" class="numbers" :items="numbers" />

    <ElCard>
      <template #header>连接</template>
      <ElDescriptions :column="1" border label-width="120">
        <ElDescriptionsItem label="情况"
          ><div class="row"
            ><StatusTag :status="linkOf(s)" dot /><span class="note">{{
              [s.linkState === 'ok' ? '' : s.linkNote, when(s.linkCheckedAt)]
                .filter(Boolean)
                .join('，')
            }}</span></div
          ></ElDescriptionsItem
        >
        <ElDescriptionsItem label="代理">
          <div class="row"
            ><span>{{ proxyText(s.proxy) }}</span
            ><span class="note">{{ shared }}</span
            ><ElButton v-if="canSwap" link type="primary" @click="change('proxy')"
              >更换代理</ElButton
            ></div
          >
        </ElDescriptionsItem>
        <ElDescriptionsItem label="凭证">
          <div class="row"
            ><span>{{ s.clientIdHint ? `ClientId ${s.clientIdHint}` : '还没填' }}</span
            ><span v-if="s.clientIdHint" class="note">ClientSecret 已保存，不显示</span
            ><ElButton v-if="canSwap" link type="primary" @click="change('key')"
              >更换凭证</ElButton
            ></div
          >
        </ElDescriptionsItem>
        <ElDescriptionsItem label="发货仓">
          <div class="row"
            ><span>{{ node }}</span
            ><span class="note">以后上架和改库存都写到这个仓</span></div
          >
        </ElDescriptionsItem>
      </ElDescriptions>
    </ElCard>

    <ElCard>
      <template #header
        ><div class="row"
          ><span>经营规则</span
          ><ElButton
            v-if="scope.canEdit && s.status !== 'draft'"
            link
            type="primary"
            @click="router.push(`/shops/settings?id=${s.id}`)"
            >{{ s.modes.length ? '修改资料和经营规则' : '去填经营规则' }}</ElButton
          ></div
        ></template
      >
      <ElDescriptions :column="wide ? 2 : 1" border label-width="140">
        <ElDescriptionsItem v-for="[k, v] in operateText(s, rules)" :key="k" :label="k">{{
          v
        }}</ElDescriptionsItem>
      </ElDescriptions>
      <p v-if="s.modes.length" class="note under"
        >系统现在只读这家店。规则先存着，上架和改价格、库存的功能做好以后才按它做。</p
      >
    </ElCard>

    <ElCard v-if="s.channels.length">
      <template #header>其他开关</template>
      <ElDescriptions :column="wide ? 2 : 1" border label-width="180">
        <ElDescriptionsItem v-for="r in REST" :key="r.key" :label="r.title"
          >{{ body[r.key] ? '开' : '关'
          }}<span v-if="s.ruleId && s.ruleOwn && r.key in s.ruleOwn" class="note"
            >，这家店单独改的</span
          ></ElDescriptionsItem
        >
      </ElDescriptions>
    </ElCard>

    <template #aside>
      <ElCard><HistoryList :items="s.history.map((h) => ({ ...h, at: when(h.at) }))" /></ElCard>
    </template>
    <ChangeLink v-model="changing" :shop="s" :kind="kind" @changed="load" />
  </DetailPage>
  <ElEmpty v-else-if="gone" :description="gone"
    ><ElButton @click="router.push('/shops/list')">回到店铺列表</ElButton></ElEmpty
  >
  <div v-else v-loading="true" class="wait" />
</template>

<script setup lang="ts">
  import { ElMessageBox } from 'element-plus'
  import { getRules, type HaulRule } from '@/api/rules'
  import { getShop, pauseShop, pullShop, resumeShop, type ShopDetail } from '@/api/shops'
  import CopyText from '@/components/business/copy-text/index.vue'
  import DetailPage from '@/components/business/detail-page/index.vue'
  import HistoryList from '@/components/business/history-list/index.vue'
  import KeyNumbers from '@/components/business/key-numbers/index.vue'
  import StatusTag from '@/components/business/status-tag/index.vue'
  import { usePoll } from '@/hooks/core/usePoll'
  import { useScopeStore } from '@/store/modules/scope'
  import { when } from '@/utils/when'
  import { bodyOf, isPulling, linkOf, num, operateText, proxyText, statusOf, todoOf } from '../data'
  import { ALL_RULES } from '../plan'
  import ChangeLink from '../modules/change-link.vue'
  import OpenSteps from '../modules/open-steps.vue'

  defineOptions({ name: 'ShopDetail' })
  const router = useRouter()
  const scope = useScopeStore()
  const wide = useMediaQuery('(min-width: 700px)')
  const id = ref(Number(useRoute().query.id))
  const s = ref<ShopDetail>()
  const rules = ref<HaulRule[]>([])
  const gone = ref('')
  const load = async () => {
    const want = id.value
    const got = await getShop(want, true)
    if (want === id.value) s.value = got
  }
  const open = async () => {
    s.value = undefined
    gone.value = ''
    try {
      await load()
      rules.value = await getRules(s.value!.teamId)
    } catch (e) {
      gone.value = (e as Error).message
    }
  }
  open()
  onBeforeRouteUpdate((to) => {
    if (Number(to.query.id) === id.value) return
    id.value = Number(to.query.id)
    open()
  })
  usePoll(load, () => !!s.value && isPulling(s.value))

  /** 正在拉、第一次还没拉完、或者没拉成，都把进度摆出来 */
  const showPull = computed(
    () =>
      s.value?.status === 'active' &&
      (isPulling(s.value) ||
        !s.value.ordersSyncedTo ||
        [s.value.runs.orders, s.value.runs.listings].some((r) => r?.state === 'failed'))
  )
  const numbers = computed(() => {
    const x = s.value!
    // 还没拉完的数不是真的数，说清楚
    const reading = ['queued', 'running'].includes(x.runs.listings?.state ?? '')
    const known = (n: number, sure: boolean) => (n || sure ? num(n) : '—')
    const seen = x.runs.listings?.state === 'done'
    return [
      {
        label: '在卖',
        value: known(x.live, seen),
        note: reading ? `还在拉，拉到 ${num(x.listed)} 个` : `店里一共 ${num(x.listed)}`
      },
      {
        label: '不知道货源的',
        value: known(x.unknown, seen),
        note: x.unknown ? '以后做认领，认领前不动它们' : undefined
      },
      {
        label: '订单',
        value: known(x.orders, !!x.ordersSyncedTo),
        note: x.ordersSyncedTo ? `更新到 ${when(x.ordersSyncedTo)}` : '还没拉完'
      }
    ]
  })
  const node = computed(() => {
    const code = s.value!.shipNode
    return code ? (s.value!.nodes.find((n) => n.code === code)?.name ?? code) : '还没选'
  })
  const shared = computed(() => {
    const p = s.value!.proxy
    return !p ? '默认的方式，不用填别的' : p.shops > 1 ? `${p.shops} 家店在用` : '只有这家店在用'
  })
  const body = computed(() => bodyOf(s.value!, rules.value))
  /** 价格维护和库存维护上面已经写了 */
  const REST = ALL_RULES.filter((r) => r.key !== 'price' && r.key !== 'stock')

  const canSwap = computed(() => scope.canEdit && s.value?.status !== 'draft')
  const changing = ref(false)
  const kind = ref<'proxy' | 'key'>('proxy')
  const change = (k: 'proxy' | 'key') => ((kind.value = k), (changing.value = true))

  const busy = ref(false)
  const act = async (work: () => Promise<ShopDetail>, said: string) => {
    busy.value = true
    try {
      s.value = await work()
      ElMessage.success(said)
    } catch {
      // 原因已经弹出来了
    } finally {
      busy.value = false
    }
  }
  const pull = () => act(() => pullShop(id.value), '开始拉了')
  const resume = () => act(() => resumeShop(id.value), '已重新启用，开始补拉停用时的订单和商品')
  const pause = () =>
    ElMessageBox.confirm(
      '停用后，系统不再读这家店的订单和商品，正在拉的拉完这次就停。沃尔玛上的商品照常在卖，不受影响。已经拉到的都留着，随时能重新启用。',
      `停用${s.value!.name}`,
      { confirmButtonText: '停用这家店', cancelButtonText: '先不', type: 'warning' }
    ).then(
      () => act(() => pauseShop(id.value), '已停用'),
      () => {}
    )
</script>

<style scoped>
  .numbers {
    background: var(--card);
  }
  .row {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 12px;
    align-items: center;
  }
  .row .el-button {
    margin-left: auto;
  }
  .note {
    font-size: var(--text-sub);
    color: var(--muted);
  }
  .under {
    margin-top: 10px;
  }
  .wait {
    height: 240px;
  }
</style>
