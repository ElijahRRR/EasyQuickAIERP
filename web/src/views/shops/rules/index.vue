<!-- 搬砖规则：定价、配送时长、数量、目标、开关合成一套，几家店共用。保存前先说清改了什么 -->
<template>
  <div class="page">
    <header>
      <h1>搬砖规则</h1>
      <p>一套可以给多家店用，改一次一起变。个别店不一样的，到那家店单独改。</p>
      <TeamPick :locked="dirty" />
    </header>
    <ElEmpty v-if="ready && !rules.length && !fresh" description="这个团队还没有搬砖规则"
      ><ElButton v-if="scope.canEdit" type="primary" @click="start">写第一套</ElButton></ElEmpty
    >
    <div v-else-if="ready" class="body">
      <ElCard class="side">
        <button
          v-for="p in rules"
          :key="p.id"
          type="button"
          :class="{ on: !fresh && p.id === id }"
          @click="pick(p.id)"
        >
          <b>{{ p.name }}</b>
          <span>{{ p.shops ? `${p.shops} 家店在用` : '还没有店用' }}</span>
        </button>
        <button v-if="fresh" type="button" class="on">
          <b>{{ fresh }}</b>
          <span>新写的，还没保存</span>
        </button>
        <ElButton v-if="scope.canEdit" class="new" @click="start">新建一套</ElButton>
      </ElCard>
      <div class="main">
        <ElCard>
          <template #header>
            <div class="top">
              <span>{{ fresh || plan?.name }}</span>
              <template v-if="scope.canEdit && plan && !fresh">
                <ElButton link type="primary" @click="start">复制成新的一套</ElButton>
                <ElButton v-if="!plan.shops" link type="danger" @click="drop">删掉这一套</ElButton>
              </template>
            </div>
          </template>
          <ElForm :disabled="!scope.canEdit || busy" label-position="top" @submit.prevent>
            <PlanForm
              v-model="draft"
              :ships="['FBA', 'FBM']"
              :was="fresh ? undefined : was"
              was-word="原来"
              :show="tried || (!fresh && dirty)"
            />
          </ElForm>
        </ElCard>
        <ElCard v-if="!fresh">
          <template #header>用这一套的店</template>
          <div v-for="s in users" :key="s.id" class="row">
            <div>
              <b>{{ s.name }}</b>
              <p>{{ apart(s) }}</p>
            </div>
            <ElButton
              v-if="scope.canEdit"
              link
              type="primary"
              @click="
                router.push(
                  s.status === 'draft' ? `/shops/add?id=${s.id}` : `/shops/settings?id=${s.id}`
                )
              "
              >单独改这家店</ElButton
            >
          </div>
          <p class="note">{{
            users.length
              ? '单独改过的项，这一套再变也不跟着变。'
              : '登记店铺第二步，或者店铺的“经营规则”里，可以选用这一套。'
          }}</p>
        </ElCard>
        <ElCard>
          <template #header>哪家店都要遵守，不能关</template>
          <ul>
            <li v-for="t in ALWAYS" :key="t">{{ t }}</li>
          </ul>
        </ElCard>
        <ElCard v-if="!fresh"><HistoryList :items="log" /></ElCard>
        <footer v-if="dirty">
          <span :class="{ need: bad && (tried || !fresh) }">{{
            bad && (tried || !fresh)
              ? `${bad}，还不能保存`
              : fresh
                ? '新写的一套，还没保存'
                : `改了 ${changes.length} 处，还没保存`
          }}</span>
          <ElButton :disabled="busy" @click="reset">{{ fresh ? '不要了' : '放弃修改' }}</ElButton>
          <ElButton type="primary" :loading="busy" @click="check">保存</ElButton>
        </footer>
      </div>
    </div>
    <div v-else v-loading="true" class="wait" />

    <ChangesDialog
      v-model="seeing"
      :title="`改“${plan?.name}”的这几处`"
      :items="changes"
      :ok="users.length ? `保存，用在 ${users.length} 家店` : '保存'"
      :busy="busy"
      @ok="save"
    />

    <ElDialog v-model="naming" title="新建一套搬砖规则" width="min(440px, 94%)">
      <ElForm label-position="top" @submit.prevent="create">
        <ElFormItem label="名字" required :error="taken ? '这个名字已经有了' : ''">
          <ElInput v-model="name" maxlength="60" placeholder="例如 家居标准" />
        </ElFormItem>
        <ElFormItem v-if="plan" label="从哪里开始">
          <ElRadioGroup v-model="from">
            <ElRadio value="copy">复制“{{ plan.name }}”再改</ElRadio>
            <ElRadio value="blank">从空白开始填</ElRadio>
          </ElRadioGroup>
        </ElFormItem>
      </ElForm>
      <template #footer>
        <ElButton @click="naming = false">取消</ElButton>
        <ElButton type="primary" :disabled="!name.trim() || taken" @click="create">去填</ElButton>
      </template>
    </ElDialog>
  </div>
</template>

<script setup lang="ts">
  import { ElMessageBox } from 'element-plus'
  import {
    createRule,
    getRuleHistory,
    getRules,
    removeRule,
    saveRule,
    type HaulRule
  } from '@/api/rules'
  import { getShops, type Happened, type Shop } from '@/api/shops'
  import HistoryList from '@/components/business/history-list/index.vue'
  import TeamPick from '@/components/business/team-pick/index.vue'
  import { useScopeStore } from '@/store/modules/scope'
  import { when } from '@/utils/when'
  import ChangesDialog, { type Change } from '../modules/changes-dialog.vue'
  import PlanForm from '../modules/plan-form.vue'
  import {
    ALWAYS,
    badOf,
    blank,
    changesOf,
    copyBody,
    effectOf,
    fromBody,
    keyLabel,
    toBody,
    type Body
  } from '../plan'

  defineOptions({ name: 'ShopsRules' })
  const router = useRouter()
  const scope = useScopeStore()
  const rules = ref<HaulRule[]>([])
  const shops = ref<Shop[]>([])
  const history = ref<Happened[]>([])
  const ready = ref(false)
  const busy = ref(false)
  const id = ref<number>()
  /** 新写的一套叫什么；空是在改已有的 */
  const fresh = ref('')
  const tried = ref(false)
  const seeing = ref(false)
  const draft = ref<Body>(blank())

  const plan = computed(() => rules.value.find((r) => r.id === id.value))
  const was = computed(() => (plan.value ? toBody(plan.value.body) : blank()))
  const users = computed(() => shops.value.filter((s) => s.ruleId === id.value))
  const log = computed(() => history.value.map((h) => ({ ...h, at: when(h.at) })))

  const show = async (to: number | undefined) => {
    id.value = to
    fresh.value = ''
    tried.value = false
    draft.value = copyBody(was.value)
    history.value = []
    if (!to) return
    const got = await getRuleHistory(to)
    if (id.value === to) history.value = got
  }
  /** 重新取这个团队的几套，停在 want 那一套；没有就停在第一套 */
  const load = async (want?: number) => {
    const team = scope.workingId
    const [r, s] = await Promise.all([getRules(team), getShops(team)])
    if (team !== scope.workingId) return
    rules.value = r
    shops.value = s
    ready.value = true
    await show(r.some((x) => x.id === want) ? want : r[0]?.id)
  }
  load()
  watch(
    () => scope.workingId,
    () => ((ready.value = false), load())
  )

  const changes = computed<Change[]>(() => {
    if (fresh.value) return []
    return changesOf(was.value, draft.value).map((c) => ({
      what: c.what,
      then: effectOf(was.value, draft.value, c.key),
      apart: users.value
        .filter((s) => s.ruleOwn && c.key in s.ruleOwn)
        .map((s) => s.name)
        .join('、')
    }))
  })
  const dirty = computed(() => !!fresh.value || !!changes.value.length)
  const bad = computed(() => {
    // 写了区间的都要写对；有店在卖的那种货，至少要有一段
    const ships = (['FBA', 'FBM'] as const).filter(
      (c) =>
        draft.value.bands.some((b) => b.channel === c) ||
        (!fresh.value && users.value.some((s) => s.channels.includes(c)))
    )
    if (!ships.length) return '还没有价格区间'
    return badOf(draft.value, ships) || (draft.value.days ? '' : '配送时长还没填')
  })
  const apart = (s: Shop) => {
    const keys = Object.keys(s.ruleOwn ?? {}) as (keyof Body)[]
    return keys.length ? `单独改了：${keys.map(keyLabel).join('、')}` : '全部跟着这一套'
  }
  const reset = () => show(plan.value?.id)
  const settled = () => {
    if (!dirty.value) return true
    ElMessage.warning('先保存或放弃这一套的修改')
    return false
  }
  const pick = (to: number) => (fresh.value || to !== id.value) && settled() && show(to)

  const check = () => {
    tried.value = true
    if (bad.value) return ElMessage.warning(`${bad.value}，还不能保存`)
    if (fresh.value) save()
    else seeing.value = true
  }
  const during = async (work: () => Promise<void>) => {
    busy.value = true
    try {
      await work()
    } catch {
      // 原因已经弹出来了，填的都还在
    } finally {
      busy.value = false
    }
  }
  const save = () =>
    during(async () => {
      const body = fromBody(draft.value)
      let to = id.value
      if (fresh.value)
        to = (await createRule({ teamId: scope.workingId, name: fresh.value, body })).id
      else {
        const { name, version } = plan.value!
        await saveRule(to!, { name, body, version })
      }
      seeing.value = false
      ElMessage.success(
        fresh.value
          ? '存好了，到店铺里就能选用它'
          : users.value.length
            ? `已保存，用在 ${users.value.length} 家店`
            : '已保存'
      )
      await load(to)
    })

  /* 新建、复制、删掉 */
  const naming = ref(false)
  const name = ref('')
  const from = ref<'copy' | 'blank'>('copy')
  const taken = computed(() => rules.value.some((p) => p.name === name.value.trim()))
  const start = () => {
    if (!settled()) return
    name.value = ''
    from.value = plan.value ? 'copy' : 'blank'
    naming.value = true
  }
  const create = () => {
    if (!name.value.trim() || taken.value) return
    draft.value = from.value === 'copy' ? copyBody(was.value) : blank()
    fresh.value = name.value.trim()
    tried.value = false
    naming.value = false
  }
  const drop = () =>
    ElMessageBox.confirm('没有店在用它，删掉不影响任何商品。', `删掉“${plan.value!.name}”`, {
      confirmButtonText: '删掉',
      cancelButtonText: '先不',
      type: 'warning'
    }).then(
      () =>
        during(async () => {
          await removeRule(id.value!)
          ElMessage.success('删掉了')
          await load()
        }),
      () => {}
    )
</script>

<style scoped lang="scss">
  @use '../page';

  .body {
    display: grid;
    grid-template-columns: 180px minmax(0, 1fr);
    gap: 12px;
    align-items: start;
  }
  .side {
    position: sticky;
    top: 0;
  }
  .side :deep(.el-card__body) {
    padding: 8px;
  }
  .side button:not(.new) {
    display: block;
    width: 100%;
    padding: 8px 12px;
    text-align: left;
    border-radius: var(--radius-button);
  }
  .side b {
    display: block;
    font-size: var(--text-main);
    font-weight: 600;
    color: var(--title);
  }
  .side span {
    font-size: var(--text-sub);
    color: var(--muted);
  }
  .side .on {
    background: var(--primary-soft);
  }
  .side .on b {
    color: var(--primary);
  }
  .side .new {
    width: 100%;
    margin-top: 8px;
  }
  .wait {
    height: 240px;
  }
  .main {
    display: grid;
    gap: 12px;
    min-width: 0;
  }
  .top {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 16px;
    align-items: center;
  }
  .top span {
    flex: 1;
  }
  .top .el-button {
    margin: 0;
  }
  .row {
    display: flex;
    gap: 6px 16px;
    align-items: center;
    padding: 8px 0;
    border-bottom: 1px solid var(--el-border-color-lighter);
  }
  .row > div {
    flex: 1;
    min-width: 0;
  }
  .row b {
    font-size: var(--text-main);
    font-weight: 500;
    color: var(--title);
  }
  .row p {
    font-size: var(--text-sub);
    color: var(--muted);
  }
  ul {
    padding-left: 18px;
    font-size: var(--text-main);
    line-height: 1.9;
    color: var(--body);
    list-style: disc;
  }
  .foot {
    display: flex;
    gap: 8px;
    justify-content: flex-end;
  }
  .foot .el-button,
  footer .el-button {
    margin: 0;
  }
  @media (width <= 900px) {
    .body {
      grid-template-columns: minmax(0, 1fr);
    }
    .side {
      position: static;
    }
  }
</style>
