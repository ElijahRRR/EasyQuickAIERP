<!-- 填一套搬砖规则：定价、配送和数量、维护、其他开关。规则页、登记店铺、单店经营规则都用这一个 -->
<template>
  <div class="plan-form">
    <section>
      <h3>定价<em>必填</em><small>售价 = 到手成本 × 倍率。到手成本是亚马逊价格加运费。</small></h3>
      <div v-if="ships.length" class="tables">
        <div v-for="c in ships" :key="c">
          <table>
            <thead
              ><tr
                ><th>{{ c }} 到手成本</th><th>倍率</th><th class="eg">举例</th><th /></tr
            ></thead>
            <tbody>
              <tr v-for="(b, i) in rowsOf(c)" :key="at(b)">
                <td
                  ><span class="range"
                    >$<ElInputNumber
                      v-model="b.from"
                      :class="{ miss: show && b.from == null }"
                      v-bind="CASH"
                      :aria-label="`${c} 第 ${i + 1} 段，从多少`" />到 $<ElInputNumber
                      v-model="b.to"
                      v-bind="CASH"
                      placeholder="不封顶"
                      :aria-label="`${c} 第 ${i + 1} 段，到多少`" /></span
                ></td>
                <td
                  ><span class="range"
                    ><ElInputNumber
                      v-model="b.rate"
                      class="rate"
                      :class="{ miss: show && !b.rate }"
                      :controls="false"
                      :precision="0"
                      :min="0"
                      :aria-label="`${c} 第 ${i + 1} 段的倍率`"
                    />%</span
                  ><small v-if="mark(b)" class="was">{{ mark(b) }}</small></td
                >
                <td class="eg">{{ example(b) }}</td>
                <td class="end"
                  ><ElButton
                    link
                    :aria-label="`删掉 ${c} 第 ${i + 1} 段`"
                    @click="body.bands.splice(at(b), 1)"
                    >删掉</ElButton
                  ></td
                >
              </tr>
              <tr v-if="!rowsOf(c).length"
                ><td colspan="4" class="none">还没有价格区间，先加一段</td></tr
              >
            </tbody>
          </table>
          <ElButton class="add" @click="add(c)">加一段</ElButton>
          <p v-if="gone(c)" class="was gone">{{ wasWord }}有，现在删掉了：{{ gone(c) }}</p>
        </div>
      </div>
      <p v-else class="note">先在上面选 FBA 或 FBM，才知道填哪张表。</p>
      <p v-if="ships.length" class="rest"
        >上面没写到的价格，都按
        <ElInputNumber
          v-model="body.restRate"
          :controls="false"
          :precision="0"
          :min="0"
          :value-on-clear="0"
          aria-label="没写到的价格按多少倍率"
        />
        % 卖。<small v-if="was && was.restRate !== body.restRate" class="was"
          >{{ wasWord }} {{ was.restRate }}%</small
        ><small>正好在两段交界的，按前面那一段。</small></p
      >
      <p v-if="show && ships.length && badBands(body, ships)" class="bad"
        >{{ badBands(body, ships) }}。</p
      >
    </section>

    <section>
      <h3>配送和数量<small>几家店共用一套时，每家店各按这些数算。</small></h3>
      <div class="grid">
        <ElFormItem
          v-for="a in AMOUNTS"
          :key="a.key"
          :label="a.label"
          label-position="top"
          :required="a.must"
          :error="show && a.must && !body[a.key] ? '必填' : ''"
        >
          <ElInput
            :model-value="body[a.key] || ''"
            :placeholder="a.must ? '' : '不填'"
            @update:model-value="(v) => (body[a.key] = toNumber(v))"
            ><template #append>{{ a.unit }}</template></ElInput
          >
          <p class="help"
            ><span v-if="was && was[a.key] !== body[a.key]" class="was"
              >{{ wasWord }} {{ amountText(a.key, was[a.key]) }}。</span
            ><span v-if="a.key === 'liveMax' && body.liveMax > WALMART_MAX" class="warn"
              >沃尔玛一般只给 5,000 个。确认这家店已经调高了再填，不然会整批退回。</span
            ><template v-else>{{ a.help }}</template></p
          >
        </ElFormItem>
      </div>
    </section>

    <button v-if="fold" type="button" class="fold" :aria-expanded="open" @click="open = !open">
      <b>价格库存维护和其他开关</b>
      <span>{{ foldText }}</span>
      <em>{{ open ? '收起' : '展开看看' }}</em>
    </button>
    <template v-if="!fold || open">
      <section v-for="sec in RULES" :key="sec.title">
        <h3
          >{{ sec.title }}<small v-if="sec.note">{{ sec.note }}</small></h3
        >
        <div v-for="r in sec.items" :key="r.key" class="rule">
          <div>
            <b>{{ r.title }}</b>
            <p>{{ covered(body, r.key) ? COVERED : body[r.key] ? r.on : r.off }}</p>
            <p v-if="r.dial && body[r.key]" class="dial"
              >{{ r.dial.before }}
              <ElInputNumber
                v-model="body[r.dial.key]"
                size="small"
                :controls="false"
                :precision="0"
                :min="0"
                :value-on-clear="0"
                :aria-label="`${r.title}：${r.dial.before}多少${r.dial.after}`"
              />
              {{ r.dial.after
              }}<small v-if="was && was[r.dial.key] !== body[r.dial.key]" class="was"
                >{{ wasWord }} {{ amountText(r.dial.key, was[r.dial.key]) }}</small
              ></p
            >
          </div>
          <small v-if="was && was[r.key] !== body[r.key]" class="was"
            >{{ wasWord }}是{{ was[r.key] ? '开' : '关' }}</small
          >
          <ElSwitch
            v-model="body[r.key]"
            :disabled="covered(body, r.key)"
            :aria-label="r.title"
            @change="follow(r.key)"
          />
        </div>
      </section>
    </template>
  </div>
</template>

<script setup lang="ts">
  import { money } from '../data'
  import {
    ALL_RULES,
    AMOUNTS,
    COVERED,
    RULES,
    WALMART_MAX,
    amountText,
    badBands,
    covered,
    rangeText,
    twin,
    type Band,
    type Body,
    type RuleKey,
    type Ship
  } from '../plan'

  defineOptions({ name: 'PlanForm' })
  const props = defineProps<{
    /** 要填哪几种货的倍率 */
    ships: Ship[]
    /** 和谁比，改过的地方在旁边写出原来的数 */
    was?: Body
    wasWord?: string
    /** 登记时先收起开关，只露出要填的 */
    fold?: boolean
    /** 标出必填没填的 */
    show?: boolean
  }>()
  const body = defineModel<Body>({ required: true })
  const open = ref(false)
  const toNumber = (v: string | number) => Math.max(0, Math.floor(Number(v)) || 0)
  /** 价格都写到分 */
  const CASH = { controls: false, min: 0, precision: 2 }
  const at = (b: Band) => body.value.bands.indexOf(b)
  const rowsOf = (c: Ship) => body.value.bands.filter((x) => x.channel === c)
  /** 新的一段接着上一段写 */
  const add = (c: Ship) => {
    const last = rowsOf(c).at(-1)
    body.value.bands.push({ channel: c, from: last?.to ?? null, to: null, rate: null })
  }
  /** 拿这一段的开头举例；从 0 开始的拿结尾 */
  const example = (b: Band) => {
    const cost = b.from || b.to
    return cost && b.rate ? `${money(cost)} 卖 ${money((cost * b.rate) / 100)}` : '填完就能看到'
  }
  const mark = (b: Band) => {
    if (!props.was) return ''
    const o = twin(props.was.bands, b)
    return !o ? '改过的' : o.rate === b.rate ? '' : `${props.wasWord} ${o.rate}%`
  }
  const gone = (c: Ship) =>
    (props.was?.bands ?? [])
      .filter((o) => o.channel === c && !twin(body.value.bands, o))
      .map((o) => `${rangeText(o)}（${o.rate}%）`)
      .join('、')
  const follow = (k: RuleKey) => {
    if (k === 'brandOnly' && body.value.brandOnly) body.value.itemOnly = true
  }
  const foldText = computed(() => {
    const off = ALL_RULES.filter((r) => !body.value[r.key])
    return off.length
      ? `关着 ${off.length} 项：${off.map((r) => r.title).join('、')}`
      : `${ALL_RULES.length} 项都开着，按现在常用的做法`
  })
</script>

<style scoped lang="scss">
  .plan-form {
    display: grid;
    gap: 22px;
  }
  h3 {
    margin-bottom: 8px;
    font-size: var(--text-block);
    font-weight: 600;
    color: var(--title);
  }
  h3 em {
    margin-left: 8px;
    font-size: var(--text-sub);
    font-style: normal;
    font-weight: 400;
    color: var(--bad);
  }
  small,
  .note,
  .help,
  .fold span {
    font-size: var(--text-sub);
    font-weight: 400;
    line-height: 18px;
    color: var(--muted);
  }
  h3 small {
    margin-left: 10px;
  }
  .help {
    width: 100%;
    margin-top: 4px;
  }
  .was {
    color: var(--primary);
  }
  .warn {
    color: var(--warn);
  }
  .bad {
    margin-top: 6px;
    font-size: var(--text-sub);
    color: var(--bad);
  }
  .tables {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(min(450px, 100%), 1fr));
    gap: 16px 28px;
    align-items: start;
  }
  table {
    width: 100%;
    font-size: var(--text-main);
    color: var(--body);
  }
  th {
    padding: 4px 8px 4px 0;
    font-size: var(--text-sub);
    font-weight: 400;
    color: var(--muted);
    text-align: left;
  }
  td {
    padding: 5px 8px 5px 0;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
    border-top: 1px solid var(--el-border-color-lighter);
  }
  td.eg,
  td.none {
    color: var(--muted);
  }
  td.end {
    padding-right: 0;
    text-align: right;
  }
  .range {
    display: inline-flex;
    gap: 4px;
    align-items: center;
  }
  .el-input-number {
    width: 76px;
  }
  .el-input-number.rate {
    width: 64px;
  }
  .el-input-number :deep(.el-input__wrapper) {
    padding: 0 8px;
  }
  .el-input-number :deep(.el-input__inner) {
    text-align: left;
  }
  td small {
    display: block;
    margin: 2px 0 0;
  }
  .add {
    margin-top: 8px;
  }
  .was {
    font-size: var(--text-sub);
  }
  .gone {
    margin-top: 6px;
  }
  .rest small {
    margin-left: 6px;
  }
  .rest {
    margin-top: 14px;
    font-size: var(--text-main);
    color: var(--body);
  }
  .rest .el-input-number {
    width: 64px;
    margin: 0 2px;
  }
  .miss :deep(.el-input__wrapper) {
    box-shadow: 0 0 0 1px var(--bad) inset;
  }
  .grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(min(240px, 100%), 1fr));
    gap: 0 24px;
  }
  .rule {
    display: flex;
    gap: 6px 16px;
    align-items: center;
    padding: 9px 0;
    border-bottom: 1px solid var(--el-border-color-lighter);
  }
  .rule > div:first-child {
    flex: 1;
    min-width: 0;
  }
  .rule b,
  .fold b {
    font-size: var(--text-main);
    font-weight: 500;
    color: var(--title);
  }
  .rule p {
    font-size: var(--text-sub);
    line-height: 1.5;
    color: var(--muted);
  }
  .rule .dial {
    margin-top: 4px;
    font-size: var(--text-main);
    color: var(--body);
  }
  .dial .el-input-number {
    width: 52px;
    margin: 0 4px;
  }
  .dial small {
    margin-left: 8px;
  }
  .fold {
    display: flex;
    flex-wrap: wrap;
    gap: 2px 12px;
    align-items: center;
    width: 100%;
    padding: 10px 14px;
    text-align: left;
    background: var(--art-gray-100);
    border-radius: var(--radius-button);
  }
  .fold span {
    flex: 1;
  }
  .fold em {
    font-size: var(--text-main);
    font-style: normal;
    color: var(--primary);
  }
  @media (width <= 600px) {
    .el-input-number {
      width: 62px;
    }
    .eg {
      display: none;
    }
    h3 small {
      display: block;
      margin-left: 0;
    }
  }
</style>
