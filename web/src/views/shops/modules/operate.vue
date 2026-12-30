<!-- 一家店的经营规则：运营模式、大类目，勾了搬砖再填搬砖规则。登记第二步和单店的“经营规则”用同一份 -->
<template>
  <ElForm class="operate" label-position="top" @submit.prevent>
    <ElFormItem label="运营模式，可以多选">
      <ElCheckboxGroup v-model="form.modes">
        <ElCheckbox v-for="m in MODES" :key="m" :value="m"
          >{{ m }}<small v-if="m !== '搬砖'">以后做</small></ElCheckbox
        >
      </ElCheckboxGroup>
      <p v-if="later.length" class="help"
        >{{ later.join('、') }}先记在店铺资料里，还没有对应的功能，系统不会做任何事。</p
      >
    </ElFormItem>
    <ElFormItem
      v-if="haul"
      label="搬砖卖哪种货，可以多选"
      required
      :error="show && !form.ships.length ? '至少选一种' : ''"
    >
      <ElCheckboxGroup v-model="form.ships" @change="form.ships.sort()">
        <ElCheckbox v-for="x in SHIPS" :key="x" :value="x">{{ x }}</ElCheckbox>
      </ElCheckboxGroup>
      <p class="help"
        >指亚马逊上由谁发货：FBA 是亚马逊，FBM 是卖家自己。没选的那种不上架，已经在架的库存改成
        0。</p
      >
    </ElFormItem>
    <ElFormItem label="运营大类目">
      <ElCheckboxGroup v-model="form.categories" :max="3">
        <ElCheckbox v-for="c in CATS" :key="c" :value="c">{{ c }}</ElCheckbox>
      </ElCheckboxGroup>
      <p class="help">{{
        form.categories.length ? '只给这家店分选中的类目，最多选三类。' : '都不选就是不限类目。'
      }}</p>
    </ElFormItem>

    <div v-if="haul" class="haul">
      <header>
        <h2>搬砖规则</h2>
        <ElSelect
          :model-value="form.plan ?? 0"
          aria-label="用哪套搬砖规则"
          @update:model-value="use"
        >
          <ElOption v-for="p in rules" :key="p.id" :value="p.id" :label="`用“${p.name}”`" />
          <ElOption :value="0" label="不用现成的，自己填" />
        </ElSelect>
        <span class="help">{{ say }}</span>
      </header>
      <PlanForm v-model="form.body" :ships="form.ships" :was="base" was-word="模板是" fold :show />
      <div v-if="!base || diff.length" class="save">
        <ElCheckbox v-model="keep">把这些存成模板，别的店也能直接用</ElCheckbox>
        <ElInput
          v-if="keep"
          v-model="form.saveAs"
          placeholder="给它起个名字，例如 家居标准"
          aria-label="模板名字"
        />
        <span v-if="keep && nameBad" class="bad">{{ nameBad }}</span>
      </div>
    </div>
  </ElForm>
</template>

<script setup lang="ts">
  import type { HaulRule } from '@/api/rules'
  import { CATS, MODES, ruleOf, type OperateForm } from '../data'
  import { copyBody, diffKeys, keyLabel, sampleOf, toBody, type Ship } from '../plan'
  import PlanForm from './plan-form.vue'

  defineOptions({ name: 'ShopOperate' })
  /** rules 是这个团队现成的几套；show 是标出没填的 */
  const props = defineProps<{ rules: HaulRule[]; show?: boolean }>()
  const form = defineModel<OperateForm>({ required: true })
  const SHIPS: Ship[] = ['FBA', 'FBM']
  const haul = computed(() => form.value.modes.includes('搬砖'))
  const later = computed(() => form.value.modes.filter((m) => m !== '搬砖'))
  const picked = computed(() => ruleOf(props.rules, form.value.plan))
  const base = computed(() => picked.value && toBody(picked.value.body))
  const diff = computed(() => (base.value ? diffKeys(base.value, form.value.body) : []))
  const say = computed(() =>
    !base.value
      ? '只用在这家店。以后也能换成现成的。'
      : diff.value.length
        ? `这家店单独改了：${diff.value.map(keyLabel).join('、')}。其余跟着“${picked.value!.name}”走。`
        : `跟着“${picked.value!.name}”走，它一改，这家店也跟着变。`
  )
  const use = (id: number) => {
    form.value.plan = id || null
    if (base.value) form.value.body = copyBody(base.value)
    keep.value = false
  }
  // 自己填的时候刚勾上一种货，那张表是空的就放一行示例
  watch(
    () => [...form.value.ships],
    (now, old) => {
      if (base.value) return
      const { bands } = form.value.body
      for (const c of now)
        if (!old.includes(c) && !bands.some((x) => x.channel === c)) bands.push(...sampleOf(c))
    }
  )
  const keep = computed({
    get: () => form.value.saveAs != null,
    set: (v) => (form.value.saveAs = v ? '' : null)
  })
  const nameBad = computed(() => {
    const name = form.value.saveAs?.trim()
    return props.rules.some((r) => r.name === name)
      ? '这个名字已经有了'
      : props.show && !name
        ? '还没起名字'
        : ''
  })
</script>

<style scoped lang="scss">
  small {
    margin-left: 4px;
    font-size: var(--text-sub);
    color: var(--muted);
  }
  .help {
    font-size: var(--text-sub);
    line-height: 18px;
    color: var(--muted);
  }
  p.help {
    width: 100%;
  }
  .haul {
    padding-top: 16px;
    border-top: 1px solid var(--line);
  }
  header {
    display: flex;
    flex-wrap: wrap;
    gap: 6px 12px;
    align-items: center;
    margin-bottom: 14px;
  }
  h2 {
    font-size: var(--text-block);
    font-weight: 700;
    color: var(--title);
  }
  header .el-select {
    width: 200px;
  }
  .save {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 12px;
    align-items: center;
    min-height: 32px;
    margin-top: 14px;
  }
  .save .el-input {
    width: 240px;
  }
  .bad {
    font-size: var(--text-sub);
    color: var(--bad);
  }
</style>
