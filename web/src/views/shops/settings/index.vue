<!-- 一家店的资料和经营规则。经营规则和登记第二步是同一份，改完只影响这家店 -->
<template>
  <div v-if="s && form" class="page">
    <ElButton class="back" link @click="leave">返回{{ s.name }}</ElButton>
    <header>
      <h1>{{ s.name }}的资料和经营规则</h1>
      <p
        >只改这家店。要几家店一起变，去改<ElButton
          link
          type="primary"
          @click="router.push('/shops/rules')"
          >搬砖规则</ElButton
        >。</p
      >
    </header>
    <ElForm label-position="top" :disabled="!scope.canEdit || busy" @submit.prevent>
      <ElCard>
        <template #header>店铺资料</template>
        <div class="grid">
          <ElFormItem label="店铺名" required :error="nameError">
            <ElInput v-model="basic.name" maxlength="60" @input="nameError = ''" />
          </ElFormItem>
          <ElFormItem label="卖家名称" required>
            <ElInput v-model="basic.sellerName" maxlength="120" />
          </ElFormItem>
          <ElFormItem v-if="nodes.length" label="发货仓">
            <ElSelect v-model="basic.shipNode"
              ><ElOption v-for="n in nodes" :key="n.code" :value="n.code" :label="n.name"
            /></ElSelect>
          </ElFormItem>
        </div>
      </ElCard>
    </ElForm>
    <ElCard>
      <template #header>经营规则</template>
      <ElForm :disabled="!scope.canEdit || busy" @submit.prevent>
        <Operate v-model="form" :rules="rules" :show="tried" />
      </ElForm>
    </ElCard>
    <footer v-if="changes.length">
      <span :class="{ need: tried && bad }">{{
        tried && bad ? `${bad}，还不能保存` : '改过了，还没保存'
      }}</span>
      <ElButton :disabled="busy" @click="reset">放弃修改</ElButton>
      <ElButton type="primary" :loading="busy" @click="check">保存</ElButton>
    </footer>
    <ChangesDialog
      v-model="seeing"
      :title="`改${s.name}的这几处`"
      :items="changes"
      :ok="`保存，只用在${s.name}`"
      :busy="busy"
      @ok="save"
    />
  </div>
  <ElEmpty v-else-if="gone" :description="gone"
    ><ElButton @click="router.push('/shops/list')">回到店铺列表</ElButton></ElEmpty
  >
  <div v-else v-loading="true" class="wait" />
</template>

<script setup lang="ts">
  import { getRules, type HaulRule } from '@/api/rules'
  import { editShop, getShop, setPlan, type ShopDetail } from '@/api/shops'
  import { useScopeStore } from '@/store/modules/scope'
  import type { HttpError } from '@/utils/http'
  import { bodyOf, operateBad, operateOf, planForm, ruleOf, type OperateForm } from '../data'
  import ChangesDialog, { type Change } from '../modules/changes-dialog.vue'
  import Operate from '../modules/operate.vue'
  import { changesOf, effectOf } from '../plan'

  defineOptions({ name: 'ShopSettings' })
  const router = useRouter()
  const scope = useScopeStore()
  const id = Number(useRoute().query.id)
  const s = ref<ShopDetail>()
  const rules = ref<HaulRule[]>([])
  const gone = ref('')
  const form = ref<OperateForm>()
  const basic = reactive({ name: '', sellerName: '', shipNode: '' })
  const nameError = ref('')
  const tried = ref(false)
  const busy = ref(false)
  const seeing = ref(false)

  const reset = () => {
    const x = s.value!
    Object.assign(basic, { name: x.name, sellerName: x.sellerName, shipNode: x.shipNode ?? '' })
    form.value = operateOf(x, rules.value)
    tried.value = false
    nameError.value = ''
  }
  onMounted(async () => {
    try {
      const got = await getShop(id, true)
      rules.value = await getRules(got.teamId)
      s.value = got
      reset()
    } catch (e) {
      gone.value = (e as Error).message
    }
  })
  const nodes = computed(() => s.value?.nodes.filter((n) => n.active) ?? [])
  const nodeName = (code: string) => nodes.value.find((n) => n.code === code)?.name ?? code

  /** 改了哪几处，保存前一条条给人看 */
  const basicChanges = computed<Change[]>(() => {
    const x = s.value!
    return [
      ...(x.name !== basic.name.trim() ? [{ what: `店铺名改成“${basic.name.trim()}”` }] : []),
      ...(x.sellerName !== basic.sellerName.trim()
        ? [{ what: `卖家名称改成“${basic.sellerName.trim()}”` }]
        : []),
      ...((x.shipNode ?? '') !== basic.shipNode
        ? [
            {
              what: `发货仓改成 ${nodeName(basic.shipNode)}`,
              then: '以后上架和改库存都写到新的仓。'
            }
          ]
        : [])
    ]
  })
  const planChanges = computed<Change[]>(() => {
    const x = s.value!
    const f = form.value!
    const was = operateOf(x, rules.value)
    const list = (v: string[], none: string) => v.join('、') || none
    const haul = f.modes.includes('搬砖')
    const same = (a: string[], b: string[]) => [...a].sort().join() === [...b].sort().join()
    const off = was.ships.filter((v) => !f.ships.includes(v))
    return [
      ...(same(was.modes, f.modes)
        ? []
        : [
            {
              what: `运营模式改成${list(f.modes, '都不做')}`,
              then:
                was.modes.includes('搬砖') && !haul
                  ? '在架商品从此不改价格和库存，亚马逊没货了也照样卖。'
                  : undefined
            }
          ]),
      ...(haul && !same(was.ships, f.ships)
        ? [
            {
              what: `改成卖 ${list(f.ships, '没选')}`,
              then: off.length ? `在架的 ${off.join('、')} 商品，库存改成 0。` : undefined
            }
          ]
        : []),
      ...(same(was.categories, f.categories)
        ? []
        : [
            {
              what: `大类目改成${list(f.categories, '不限')}`,
              then: '以后按新的类目分商品，已经在架的不动。'
            }
          ]),
      ...(haul && was.plan !== f.plan
        ? [{ what: `搬砖规则换成“${ruleOf(rules.value, f.plan)?.name ?? '这家店单独一套'}”` }]
        : []),
      ...(haul
        ? changesOf(bodyOf(x, rules.value), f.body).map((c) => ({
            what: c.what,
            then: effectOf(was.body, f.body, c.key)
          }))
        : []),
      ...(haul && f.saveAs?.trim() ? [{ what: `存成模板“${f.saveAs.trim()}”` }] : [])
    ]
  })
  const changes = computed(() =>
    s.value && form.value ? [...basicChanges.value, ...planChanges.value] : []
  )
  const bad = computed(() =>
    !basic.name.trim()
      ? '店铺名不能空着'
      : !basic.sellerName.trim()
        ? '卖家名称不能空着'
        : operateBad(form.value!, rules.value)
  )
  const leave = () => router.push(`/shops/detail?id=${id}`)
  const check = () => {
    tried.value = true
    if (bad.value) return ElMessage.warning(`${bad.value}，还不能保存`)
    seeing.value = true
  }
  const save = async () => {
    busy.value = true
    try {
      if (basicChanges.value.length)
        s.value = await editShop(id, {
          name: basic.name.trim(),
          sellerName: basic.sellerName.trim(),
          shipNode: basic.shipNode || null
        }).catch((e: HttpError) => {
          if (e.field === 'name') nameError.value = e.message
          ElMessage.error(e.message)
          throw e
        })
      if (planChanges.value.length) await setPlan(id, planForm(form.value!, rules.value))
      ElMessage.success('已保存')
      leave()
    } catch {
      // 哪里不对已经说过了，填的都还在
      seeing.value = false
    } finally {
      busy.value = false
    }
  }
</script>

<style scoped lang="scss">
  @use '../page';

  .back {
    justify-self: start;
    margin-bottom: -8px;
  }
  header p .el-button {
    padding: 0;
    font-size: inherit;
    vertical-align: baseline;
  }
  .grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(min(240px, 100%), 1fr));
    gap: 0 24px;
  }
  .wait {
    height: 240px;
  }
  footer .el-button {
    margin: 0;
  }
</style>
