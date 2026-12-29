<!-- 登记一家新店：连上、定经营规则（可以不填）、核对启用。启用后马上拉历史订单和在线商品 -->
<template>
  <div v-loading="loading" class="page">
    <ElButton class="back" link @click="router.push('/shops/list')">返回店铺列表</ElButton>
    <header>
      <h1>{{ form.name.trim() ? `登记${form.name.trim()}` : '登记店铺' }}</h1>
      <p>点“下一步”就自动存下，随时可以离开，回来接着填。</p>
    </header>
    <ElSteps :active="step" finish-status="success" class="bar">
      <ElStep v-for="(s, i) in STEPS" :key="s" :title="s" @click="i < step && (step = i)" />
    </ElSteps>

    <ElCard v-if="!loading">
      <ElForm v-show="step === 0" label-position="top" @submit.prevent>
        <div class="grid">
          <ElFormItem label="店铺名" required :error="nameError">
            <ElInput
              v-model="form.name"
              maxlength="60"
              placeholder="例如 示例店 K"
              @input="nameError = ''"
            />
            <p class="help">自己认得就行，以后可以改，不影响订单和商品。</p>
          </ElFormItem>
          <ElFormItem label="卖家名称" required>
            <ElInput v-model="form.seller" maxlength="120" placeholder="例如 Example Home" />
            <p class="help">沃尔玛后台显示的卖家名称。</p>
          </ElFormItem>
          <ElFormItem v-if="scope.isAll" label="属于哪个团队" required>
            <ElSelect v-model="form.team" :disabled="!!shop" @change="loadTeam"
              ><ElOption v-for="t in scope.teams" :key="t.id" :value="t.id" :label="t.name"
            /></ElSelect>
            <p class="help">存下以后不能换团队。</p>
          </ElFormItem>
        </div>
        <h2>店铺凭证</h2>
        <div class="grid">
          <ElFormItem label="ClientId" :required="!saved"
            ><ElInput
              v-model="form.clientId"
              autocomplete="off"
              :placeholder="saved ? `已存 ${saved}` : ''"
          /></ElFormItem>
          <ElFormItem
            label="ClientSecret"
            :required="!saved"
            :error="halfKey ? '两个要一起填' : ''"
          >
            <ElInput
              v-model="form.secret"
              type="password"
              autocomplete="new-password"
              :placeholder="saved ? '已存，要换才填' : ''"
            />
            <p class="help">存下以后谁都看不到原文，只能换新的。</p>
          </ElFormItem>
        </div>
        <h2>代理</h2>
        <ProxyPick v-model="proxy" :proxies="proxies" :now="shop?.proxy ?? null" />
        <div class="test">
          <ElButton :loading="testing" :disabled="!!cannotTest" @click="test">{{
            answer || passed ? '再测一次' : '测试连接'
          }}</ElButton>
          <span class="help">{{
            cannotTest || '会先存下上面填的，再用它连一次沃尔玛。只读，不改店铺。'
          }}</span>
          <LinkAnswer
            v-if="testing || answer || passed"
            :busy="testing"
            :state="passed ? 'ok' : (answer?.state ?? 'network')"
            :note="answer?.note ?? ''"
          />
          <div v-if="passed && shop" class="read">
            <dl>
              <dt>Partner ID</dt>
              <dd><CopyText label="" :value="shop.partnerId ?? ''" /></dd>
              <dt>仓库</dt>
              <dd>
                <ElRadioGroup v-model="form.node">
                  <ElRadio v-for="n in nodes" :key="n.code" :value="n.code">{{ n.name }}</ElRadio>
                </ElRadioGroup>
                <p class="help">{{
                  nodes.length
                    ? `读到 ${nodes.length} 个，选以后上架和改库存用的那个。`
                    : '沃尔玛说这家店还没有发货仓。到沃尔玛后台建好，再测一次。'
                }}</p>
              </dd>
            </dl>
          </div>
        </div>
      </ElForm>

      <div v-if="step === 1">
        <p class="lead"
          >这一步可以先不填。没填也能启用，系统只读订单和在线商品，不上架、不改价格和库存。</p
        >
        <Operate v-model="rule" :rules="rules" :show="tried" />
      </div>

      <div v-if="step === 2 && shop">
        <ElAlert
          v-if="lack.length || !shop.modes.length"
          type="warning"
          :closable="false"
          show-icon
          :title="
            lack.length
              ? `还差${lack.join('、')}，先不能启用。`
              : '经营规则还没填。可以先启用，订单和在线商品照常读，以后再补。'
          "
        />
        <section v-for="[title, back, items] in review" :key="title">
          <h2>{{ title }}<ElButton link type="primary" @click="step = back">修改</ElButton></h2>
          <ElDescriptions :column="wide ? 2 : 1" border label-width="130">
            <ElDescriptionsItem v-for="[k, v] in items" :key="k" :label="k">{{
              v
            }}</ElDescriptionsItem>
          </ElDescriptions>
        </section>
        <p v-if="!lack.length" class="lead after"
          >点启用以后，系统马上拉全部历史订单和在线商品。沃尔玛最多给最近 180
          天的订单。能看到进度，不用等在这里。</p
        >
      </div>

      <div class="foot">
        <ElButton v-if="step" @click="step--">上一步</ElButton>
        <span />
        <ElButton v-if="!block" :disabled="busy" @click="leave">先存着</ElButton>
        <ElButton v-if="step === 1 && ruleBad" @click="step = 2">以后再填</ElButton>
        <ElButton
          v-if="step < 2"
          type="primary"
          :disabled="!!block || testing"
          :loading="busy"
          @click="next"
          >{{ block || (step === 1 && !rule.modes.length ? '先不填，下一步' : '下一步') }}</ElButton
        >
        <ElButton v-else type="primary" :disabled="!!lack.length" :loading="busy" @click="enable"
          >启用这家店</ElButton
        >
      </div>
    </ElCard>
  </div>
</template>

<script setup lang="ts">
  import { getRules, type HaulRule } from '@/api/rules'
  import {
    createShop,
    editShop,
    enableShop,
    getProxies,
    getShop,
    setPlan,
    testLink,
    type LinkAnswer as Answer,
    type LinkForm,
    type Proxy,
    type ProxyForm,
    type ShopDetail
  } from '@/api/shops'
  import CopyText from '@/components/business/copy-text/index.vue'
  import { useScopeStore } from '@/store/modules/scope'
  import { useWorktabStore } from '@/store/modules/worktab'
  import { HttpError, newRequestId } from '@/utils/http'
  import { missing, operateBad, operateOf, operateText, planForm, proxyText } from '../data'
  import LinkAnswer from '../modules/link-answer.vue'
  import Operate from '../modules/operate.vue'
  import ProxyPick from '../modules/proxy-pick.vue'

  defineOptions({ name: 'ShopAdd' })
  const router = useRouter()
  const route = useRoute()
  const scope = useScopeStore()
  const wide = useMediaQuery('(min-width: 700px)')
  const tabs = useWorktabStore()
  const STEPS = ['基础连接信息', '经营规则（可以不填）', '核对并启用']

  const shop = ref<ShopDetail>()
  const rules = ref<HaulRule[]>([])
  const proxies = ref<Proxy[]>([])
  const loading = ref(true)
  const busy = ref(false)
  const step = ref(0)
  const form = reactive({
    name: '',
    seller: '',
    team: scope.workingId,
    clientId: '',
    secret: '',
    node: ''
  })
  const proxy = ref<ProxyForm | null | undefined>(null)
  const rule = ref(operateOf(undefined, []))
  const nameError = ref('')

  /** 搬砖规则和代理都是一个团队一份 */
  const loadTeam = async () => {
    ;[rules.value, proxies.value] = await Promise.all([getRules(form.team), getProxies(form.team)])
    rule.value = operateOf(shop.value, rules.value)
  }
  onMounted(async () => {
    try {
      const id = Number(route.query.id)
      if (id) {
        const got = await getShop(id)
        if (got.status !== 'draft') return router.replace(`/shops/detail?id=${id}`)
        shop.value = got
        Object.assign(form, { name: got.name, seller: got.sellerName, team: got.teamId })
        form.node = got.shipNode ?? ''
        if (got.linkState === 'ok') step.value = got.modes.length ? 2 : 1
      }
      await loadTeam()
      loading.value = false
    } catch {
      router.replace('/shops/list')
    }
  })

  /* ── 第一步：连上 ─────────────────────── */
  const saved = computed(() => shop.value?.clientIdHint)
  const nodes = computed(() => shop.value?.nodes.filter((n) => n.active) ?? [])
  const halfKey = computed(() => !form.clientId.trim() !== !form.secret)
  /** 凭证或代理和存着的不一样。不一样的话，上次的测试就不算了 */
  const linkDirty = computed(() => {
    const p = proxy.value
    return (
      !!(form.clientId || form.secret) ||
      (p && 'id' in p ? p.id : p) !== (shop.value?.proxy?.id ?? null)
    )
  })
  const passed = computed(() => shop.value?.linkState === 'ok' && !linkDirty.value)
  const block = computed(() =>
    step.value
      ? ''
      : !form.name.trim()
        ? '先写店铺名'
        : !form.seller.trim()
          ? '先写卖家名称'
          : halfKey.value
            ? '凭证还没填完整'
            : proxy.value === undefined
              ? '代理还没填完整'
              : ''
  )
  const cannotTest = computed(
    () => block.value || (saved.value || form.clientId ? '' : '填好凭证就能测试连接。')
  )
  const store = async () => {
    const basic = { name: form.name.trim(), sellerName: form.seller.trim() }
    const link: LinkForm = {
      proxy: proxy.value ?? null,
      ...(form.clientId && { clientId: form.clientId.trim(), clientSecret: form.secret })
    }
    try {
      if (!shop.value) {
        shop.value = await createShop({ ...basic, teamId: form.team, link })
        // 地址里带上，刷新也还在
        router.replace({ query: { id: shop.value.id } })
      } else {
        const shipNode = passed.value && form.node ? form.node : null
        shop.value = await editShop(shop.value.id, {
          ...basic,
          shipNode,
          ...(linkDirty.value && { link })
        })
      }
    } catch (e) {
      const { field, message } = e as HttpError
      if (field === 'name') nameError.value = message
      else ElMessage.error(message)
      step.value = 0
      throw e
    }
    form.clientId = form.secret = ''
    if (proxy.value && !('id' in proxy.value)) proxies.value = await getProxies(form.team)
  }

  const testing = ref(false)
  const answer = ref<Pick<Answer, 'state' | 'note'>>()
  watch(linkDirty, (v) => v && (answer.value = undefined))
  const test = async () => {
    testing.value = true
    answer.value = undefined
    try {
      await store()
      answer.value = await testLink(shop.value!.id)
      shop.value = await getShop(shop.value!.id)
      form.node = shop.value.shipNode ?? ''
    } catch (e) {
      if (e instanceof HttpError && !nameError.value && shop.value)
        answer.value = { state: 'network', note: e.message }
    } finally {
      testing.value = false
    }
  }

  /* ── 第二步：经营规则 ─────────────────── */
  const tried = ref(false)
  const ruleBad = computed(() => operateBad(rule.value, rules.value))
  /** 什么都没填，也没存过，就不用存 */
  const ruleEmpty = computed(
    () => !rule.value.modes.length && !rule.value.categories.length && !shop.value?.modes.length
  )
  const storeRule = async () => {
    if (ruleEmpty.value) return
    shop.value = await setPlan(shop.value!.id, planForm(rule.value, rules.value))
    if (rule.value.saveAs) rules.value = await getRules(form.team)
    rule.value = operateOf(shop.value, rules.value)
  }

  const during = async (work: () => Promise<unknown>) => {
    busy.value = true
    try {
      await work()
      return true
    } catch {
      // 哪里不对已经说过了，留在这一页让人改
      return false
    } finally {
      busy.value = false
    }
  }
  const next = async () => {
    if (step.value === 1 && ruleBad.value) {
      tried.value = true
      return ElMessage.warning(`${ruleBad.value}。急着启用可以点“以后再填”`)
    }
    if (await during(step.value ? storeRule : store)) {
      step.value++
      tried.value = false
    }
  }
  const leave = async () => {
    const keep = step.value === 1 && !ruleBad.value
    const ok = await during(async () => {
      await store()
      if (keep) await storeRule()
    })
    if (!ok) return
    ElMessage.success(
      step.value === 1 && !keep
        ? '店铺资料存下了。经营规则没填完整，没有存'
        : '已存下，在店铺列表里点“接着登记”就能回来'
    )
    router.push('/shops/list')
  }

  /* ── 第三步：核对并启用 ───────────────── */
  const lack = computed(() => (shop.value ? missing(shop.value) : []))
  const review = computed<[string, number, [string, string][]][]>(() => {
    const s = shop.value!
    const node = s.nodes.find((n) => n.code === s.shipNode)
    return [
      [
        '基础连接信息',
        0,
        [
          ['店铺名', s.name],
          ['卖家名称', s.sellerName],
          ['团队', s.teamName],
          ['怎么连', proxyText(s.proxy)],
          ['Partner ID', s.partnerId ?? '测试通过后才有'],
          ['仓库', node?.name ?? (s.partnerId ? '还没选' : '测试通过后才有')]
        ]
      ],
      ['经营规则', 1, operateText(s, rules.value)]
    ]
  })
  // 网断了再点一次还是这个编号，后台不会启用两遍
  const requestId = newRequestId()
  const enable = async () => {
    const id = shop.value!.id
    if (!(await during(() => enableShop(id, requestId)))) return
    await router.replace(`/shops/detail?id=${id}`)
    tabs.removeTab('/shops/add')
  }
</script>

<style scoped lang="scss">
  @use '../page';

  .back {
    justify-self: start;
    margin-bottom: -8px;
  }
  .bar {
    padding: 12px 20px 8px;
    background: var(--card);
    border: 1px solid var(--card-line);
    border-radius: var(--radius-card);
  }
  .bar :deep(.el-step__title) {
    font-size: var(--text-main);
    line-height: 26px;
  }
  .grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 0 24px;
  }
  h2 {
    display: flex;
    gap: 12px;
    align-items: center;
    margin: 6px 0 10px;
    font-size: var(--text-block);
    font-weight: 600;
    color: var(--title);
  }
  section + section h2 {
    margin-top: 18px;
  }
  .help {
    width: 100%;
    margin-top: 4px;
    font-size: var(--text-sub);
    line-height: 18px;
    color: var(--muted);
  }
  .lead {
    margin-bottom: 14px;
    font-size: var(--text-main);
    color: var(--muted);
  }
  .after {
    margin: 16px 0 0;
  }
  .test {
    display: grid;
    gap: 10px;
    justify-items: start;
  }
  .test > .el-alert,
  .read {
    width: 100%;
  }
  .read {
    padding: 12px 14px;
    font-size: var(--text-main);
    background: var(--ok-soft);
    border-radius: var(--radius-button);
  }
  dl {
    display: grid;
    grid-template-columns: 76px minmax(0, 1fr);
    gap: 6px 12px;
    align-items: baseline;
  }
  dt {
    color: var(--muted);
  }
  dd {
    color: var(--title);
  }
  .missing {
    margin: 8px 0 14px;
  }
  .missing li {
    display: flex;
    gap: 12px;
    align-items: center;
    font-size: var(--text-main);
    line-height: 28px;
  }
  .missing b {
    font-weight: 500;
    color: var(--title);
  }
  .missing span {
    color: var(--muted);
  }
  .foot {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    padding-top: 14px;
    margin-top: 18px;
    border-top: 1px solid var(--line);
  }
  .foot span {
    flex: 1;
  }
  .foot .el-button {
    margin: 0;
  }
  @media (width <= 600px) {
    .grid {
      grid-template-columns: minmax(0, 1fr);
    }
  }
</style>
