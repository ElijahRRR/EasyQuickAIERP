<!-- 审核设置：机审按这几样算。采购方、几个数、黑名单邮编合成一份，一个团队一份 -->
<template>
  <div class="page">
    <header>
      <ElButton link @click="router.push('/orders/review')">返回待审订单</ElButton>
      <h1>审核设置</h1>
      <p>机审按这几样判断一单能不能买。</p>
      <TeamPick :locked="dirty" />
    </header>
    <div v-if="was" class="main">
      <ElAlert
        v-if="!was.version && !dirty"
        type="warning"
        title="还没有采购方，机审算不出成本，每一单都会等你决定"
        :closable="false"
        show-icon
      />
      <ElForm :disabled="!scope.canEdit || busy" label-position="top" @submit.prevent>
        <ElCard>
          <template #header
            >采购方<small
              >几个采购方都接的货，按汇率最低的算。到手成本是亚马逊价格加运费。</small
            ></template
          >
          <div class="scroll">
            <table>
              <thead
                ><tr
                  ><th>名字</th><th>接哪种货</th><th>到手成本</th><th>汇率</th><th>在用</th
                  ><th /></tr
              ></thead>
              <tbody>
                <tr v-for="(s, i) in draft.suppliers" :key="s.key">
                  <td
                    ><ElInput
                      v-model="s.name"
                      :class="{ miss: tried && !s.name.trim() }"
                      maxlength="60"
                      :aria-label="`第 ${i + 1} 个采购方的名字`"
                  /></td>
                  <td
                    ><ElSegmented
                      v-model="s.channel"
                      :options="['FBA', 'FBM']"
                      :aria-label="`${s.name}接哪种货`"
                  /></td>
                  <td
                    ><span class="range"
                      >$<ElInputNumber
                        v-model="s.from"
                        v-bind="CASH"
                        :aria-label="`${s.name}从多少`" />到 $<ElInputNumber
                        v-model="s.to"
                        v-bind="CASH"
                        placeholder="不封顶"
                        :aria-label="`${s.name}到多少`" /></span
                  ></td>
                  <td
                    ><ElInputNumber
                      v-model="s.rate"
                      :class="{ miss: tried && !s.rate }"
                      :controls="false"
                      :min="0"
                      :max="100"
                      placeholder="0.00"
                      :aria-label="`${s.name}的汇率`"
                  /></td>
                  <td><ElSwitch v-model="s.on" :aria-label="`${s.name}在用`" /></td>
                  <td class="end"
                    ><ElButton
                      link
                      :aria-label="`删掉${s.name || `第 ${i + 1} 个`}`"
                      @click="draft.suppliers.splice(i, 1)"
                      >删掉</ElButton
                    ></td
                  >
                </tr>
                <tr v-if="!draft.suppliers.length"
                  ><td colspan="6" class="none">还没有采购方，先加一个</td></tr
                >
              </tbody>
            </table>
          </div>
          <ElButton class="add" @click="add">加一个采购方</ElButton>
        </ElCard>

        <ElCard>
          <template #header>怎么算<small>已经填好的是现在用的数，可以改。</small></template>
          <div class="grid">
            <ElFormItem v-for="n in NUMBERS" :key="n.key" :label="n.label">
              <ElInputNumber
                v-model="draft[n.key]"
                :controls="false"
                :min="n.min"
                :max="n.max"
                :class="{ miss: draft[n.key] == null }"
              />
              <p class="help">{{ n.help(draft[n.key]) }}</p>
            </ElFormItem>
          </div>
        </ElCard>

        <ElCard>
          <template #header>黑名单邮编<small>寄到这些邮编的，机审直接建议拒绝。</small></template>
          <ElInput
            v-model="draft.zips"
            type="textarea"
            :autosize="{ minRows: 3, maxRows: 12 }"
            placeholder="例如 99950。可以一次粘贴很多个，用空格、逗号或换行隔开"
            aria-label="黑名单邮编"
          />
          <p class="help" :class="{ bad: zips.bad.length }">{{
            zips.bad.length
              ? `这几个不是 5 位邮编：${zips.bad.slice(0, 5).join('、')}`
              : `一共 ${zips.good.length} 个`
          }}</p>
        </ElCard>
      </ElForm>
      <ElCard><HistoryList :items="log" /></ElCard>
      <footer v-if="dirty">
        <span :class="{ need: tried && wrong }">{{
          tried && wrong ? `${wrong}，还不能保存` : '保存后，没发货的订单马上按新的重新算一遍'
        }}</span>
        <ElButton :disabled="busy" @click="reset">放弃修改</ElButton>
        <ElButton type="primary" :loading="busy" @click="save">保存</ElButton>
      </footer>
    </div>
    <ElEmpty v-else-if="error" :description="error"
      ><ElButton type="primary" @click="load">再试一次</ElButton></ElEmpty
    >
    <div v-else v-loading="true" class="wait" />
  </div>
</template>

<script setup lang="ts">
  import { getOrderRules, saveOrderRules, type OrderRules, type OrderRulesPage } from '@/api/orders'
  import HistoryList from '@/components/business/history-list/index.vue'
  import TeamPick from '@/components/business/team-pick/index.vue'
  import { useScopeStore } from '@/store/modules/scope'
  import { when } from '@/utils/when'

  defineOptions({ name: 'OrderSettings' })
  const router = useRouter()
  const scope = useScopeStore()

  const CASH = { controls: false, precision: 2, min: 0, valueOnClear: null } as const
  type NumberKey = 'capRate' | 'taxRate' | 'maxDays' | 'minSimilarity'
  type Num = number | null | undefined
  const NUMBERS: {
    key: NumberKey
    label: string
    min: number
    max: number
    help: (v: Num) => string
  }[] = [
    {
      key: 'capRate',
      label: '限价比例',
      min: 0.01,
      max: 2,
      help: (v) =>
        `采购成本最多是订单金额乘这个数。${v ? `卖 $100 的，成本超过 $${(100 * v).toFixed(2)} 就建议拒绝。` : ''}`
    },
    {
      key: 'taxRate',
      label: '税费系数',
      min: 1,
      max: 2,
      help: (v) => `成本再乘这个数，算上税。${v ? `$100 的货按 $${(100 * v).toFixed(2)} 算。` : ''}`
    },
    {
      key: 'maxDays',
      label: '最长配送时长',
      min: 1,
      max: 60,
      help: (v) => `单位是天。${v ? `满 ${v} 天才送到的，建议拒绝。` : ''}`
    },
    {
      key: 'minSimilarity',
      label: '标题相似度',
      min: 0,
      max: 1,
      help: (v) => `1 是一模一样。${v == null ? '' : `低于 ${v} 的，怕不是同一个商品，由你看。`}`
    }
  ]

  interface Row {
    key: number
    name: string
    channel: 'FBA' | 'FBM'
    from: number | null
    to: number | null
    rate: number | undefined
    on: boolean
  }
  type Draft = Record<NumberKey, Num> & { suppliers: Row[]; zips: string }
  let made = 0
  const toDraft = (r: OrderRules): Draft => ({
    suppliers: r.suppliers.map((s) => ({
      ...s,
      key: ++made,
      from: Number(s.from),
      to: s.to == null ? null : Number(s.to),
      rate: Number(s.rate)
    })),
    zips: r.zips.join('\n'),
    capRate: Number(r.capRate),
    taxRate: Number(r.taxRate),
    maxDays: r.maxDays,
    minSimilarity: Number(r.minSimilarity)
  })

  const was = ref<OrderRulesPage>()
  const draft = ref<Draft>({
    suppliers: [],
    zips: '',
    capRate: 0,
    taxRate: 0,
    maxDays: 0,
    minSimilarity: 0
  })
  const error = ref('')
  const busy = ref(false)
  const tried = ref(false)

  const load = async () => {
    const team = scope.workingId
    error.value = ''
    try {
      const got = await getOrderRules(team)
      if (team !== scope.workingId) return
      was.value = got
      reset()
    } catch (e) {
      if (team === scope.workingId) error.value = (e as Error).message
    }
  }
  const reset = () => {
    draft.value = toDraft(was.value!.body)
    tried.value = false
  }
  load()
  watch(
    () => scope.workingId,
    () => ((was.value = undefined), load())
  )
  const log = computed(() => was.value?.history.map((h) => ({ ...h, at: when(h.at) })) ?? [])

  const zips = computed(() => {
    const all = draft.value.zips.split(/[\s,，、;；]+/).filter(Boolean)
    // 60606-6771 也认，存前 5 位
    const good = all.filter((z) => /^\d{5}(-\d{4})?$/.test(z)).map((z) => z.slice(0, 5))
    return {
      good: [...new Set(good)].sort(),
      bad: all.filter((z) => !/^\d{5}(-\d{4})?$/.test(z))
    }
  })
  const body = computed<OrderRules>(() => ({
    suppliers: draft.value.suppliers.map((s) => ({
      name: s.name.trim(),
      channel: s.channel,
      from: String(s.from ?? 0),
      to: s.to == null ? null : String(s.to),
      rate: String(s.rate ?? ''),
      on: s.on
    })),
    zips: zips.value.good,
    capRate: String(draft.value.capRate ?? ''),
    taxRate: String(draft.value.taxRate ?? ''),
    maxDays: draft.value.maxDays ?? 0,
    minSimilarity: String(draft.value.minSimilarity ?? '')
  }))
  /** 两边都从同一个地方换算，0.90 和 0.9 才算一样 */
  const plain = (d: Draft) =>
    JSON.stringify({ ...d, suppliers: d.suppliers.map((s) => ({ ...s, key: 0 })) })
  const dirty = computed(() => !!was.value && plain(draft.value) !== plain(toDraft(was.value.body)))
  const wrong = computed(() => {
    for (const [i, s] of draft.value.suppliers.entries()) {
      const who = s.name.trim() || `第 ${i + 1} 个采购方`
      if (!s.name.trim()) return `${who}还没写名字`
      if (!s.rate) return `${who}还没写汇率`
      if (s.to != null && s.to < (s.from ?? 0)) return `${who}的到手成本，后面的数要比前面大`
    }
    const none = NUMBERS.find((n) => draft.value[n.key] == null)
    if (none) return `${none.label}还没填`
    if (!Number.isInteger(draft.value.maxDays)) return '最长配送时长要填整数'
    return zips.value.bad.length ? '黑名单里有不是 5 位的邮编' : ''
  })
  const add = () =>
    draft.value.suppliers.push({
      key: ++made,
      name: '',
      channel: 'FBA',
      from: 0,
      to: null,
      rate: undefined,
      on: true
    })
  const save = async () => {
    tried.value = true
    if (wrong.value) return ElMessage.warning(`${wrong.value}，还不能保存`)
    busy.value = true
    try {
      await saveOrderRules({
        teamId: scope.workingId,
        body: body.value,
        version: was.value!.version
      })
      ElMessage.success('已保存，正在按新的重新算')
      await load()
    } catch {
      // 原因已经弹出来了，填的都还在
    } finally {
      busy.value = false
    }
  }
</script>

<style scoped lang="scss">
  @use '../../shops/page';

  .main,
  .el-form {
    display: grid;
    gap: 12px;
    min-width: 0;
  }
  .el-form > * {
    min-width: 0;
  }
  small {
    margin-left: 10px;
    font-size: var(--text-sub);
    font-weight: 400;
    color: var(--muted);
  }
  .scroll {
    overflow-x: auto;
  }
  table {
    width: 100%;
    min-width: 660px;
    font-size: var(--text-main);
    color: var(--body);
  }
  th {
    padding: 4px 12px 4px 0;
    font-size: var(--text-sub);
    font-weight: 400;
    color: var(--muted);
    text-align: left;
  }
  td {
    padding: 6px 12px 6px 0;
    white-space: nowrap;
    border-top: 1px solid var(--el-border-color-lighter);
  }
  td .el-input {
    width: 150px;
  }
  td .el-input-number {
    width: 80px;
  }
  .el-input-number :deep(.el-input__wrapper) {
    padding: 0 8px;
  }
  .el-input-number :deep(.el-input__inner) {
    text-align: left;
  }
  .miss :deep(.el-input__wrapper),
  .miss.el-input :deep(.el-input__wrapper) {
    box-shadow: 0 0 0 1px var(--bad) inset;
  }
  .range {
    display: inline-flex;
    gap: 4px;
    align-items: center;
  }
  .none {
    color: var(--muted);
  }
  .end {
    padding-right: 0;
    text-align: right;
  }
  .add {
    margin-top: 8px;
  }
  .grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(min(220px, 100%), 1fr));
    gap: 4px 24px;
  }
  .grid .el-form-item {
    margin-bottom: 8px;
  }
  .help {
    width: 100%;
    margin-top: 4px;
    font-size: var(--text-sub);
    line-height: 18px;
    color: var(--muted);
  }
  .help.bad {
    color: var(--bad);
  }
  footer span {
    flex: 1;
  }
  footer .el-button {
    margin: 0;
  }
  .wait {
    height: 240px;
  }
</style>
