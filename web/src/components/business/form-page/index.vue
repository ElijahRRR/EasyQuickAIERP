<!--
  填写页：分组填写，改过的地方写出原来的值，底部一直显示改了几处。
  不自动保存；没保存就离开会提醒；保存失败时，填的内容都留着。
-->
<template>
  <div class="form-page">
    <header>
      <h1>{{ title }}</h1>
      <p><slot name="summary" /></p>
    </header>

    <ElForm ref="formRef" :model="form" label-position="top" @submit.prevent>
      <ElCard v-for="s in sections" :key="s.title">
        <h2>{{ s.title }}</h2>
        <p v-if="s.note" class="note">{{ s.note }}</p>
        <div class="grid">
          <ElFormItem
            v-for="i in s.items"
            :key="i.key"
            :prop="i.key"
            :label="i.label"
            :rules="i.rules"
          >
            <ElSwitch
              v-if="i.type === 'switch'"
              v-model="form[i.key]"
              active-text="开"
              inactive-text="关"
            />
            <ElSelect
              v-else-if="i.type === 'select'"
              v-model="form[i.key]"
              :multiple="!!i.multiple"
              :multiple-limit="i.multiple ?? 0"
              :placeholder="i.multiple ? '不限' : '请选择'"
            >
              <ElOption v-for="o in i.options" :key="o" :label="o" :value="o" />
            </ElSelect>
            <ElInput
              v-else-if="i.type === 'number'"
              v-model.number="form[i.key]"
              inputmode="decimal"
            >
              <template v-if="i.unit" #append>{{ i.unit }}</template>
            </ElInput>
            <ElInput v-else v-model="form[i.key]" />
            <p class="help">
              <span v-if="changed.includes(i.key)" class="was"
                >原来是 {{ show(i, saved[i.key]) }}</span
              >
              {{ i.help }}
            </p>
          </ElFormItem>
        </div>
      </ElCard>
    </ElForm>

    <footer v-if="changed.length">
      <span>{{ error || `改了 ${changed.length} 处，还没保存` }}</span>
      <ElButton :disabled="saving" @click="reset">放弃修改</ElButton>
      <ElButton type="primary" :loading="saving" @click="submit"
        >保存 {{ changed.length }} 处修改</ElButton
      >
    </footer>
  </div>
</template>

<script setup lang="ts">
  import { ElMessageBox, type FormInstance, type FormItemRule } from 'element-plus'

  defineOptions({ name: 'FormPage' })

  type Values = Record<string, any>
  export interface FormField {
    key: string
    label: string
    type?: 'text' | 'number' | 'select' | 'switch'
    options?: string[]
    /** 能选几个；不写就是单选 */
    multiple?: number
    unit?: string
    /** 改了会影响什么 */
    help?: string
    rules?: FormItemRule[]
  }
  export interface FormSection {
    title: string
    note?: string
    items: FormField[]
  }
  const props = defineProps<{
    title: string
    sections: FormSection[]
    /** 现在生效的值 */
    values: Values
    /** 保存改过的几项；失败就抛出错误，错误文字会显示给用户 */
    save: (changes: Values) => Promise<void>
  }>()

  const formRef = ref<FormInstance>()
  const saved = ref<Values>({ ...props.values })
  const form = ref<Values>({ ...props.values })
  const saving = ref(false)
  const error = ref('')
  const changed = computed(() =>
    Object.keys(saved.value).filter(
      (k) => JSON.stringify(form.value[k]) !== JSON.stringify(saved.value[k])
    )
  )
  const show = (i: FormField, v: any) =>
    i.type === 'switch'
      ? v
        ? '开'
        : '关'
      : Array.isArray(v)
        ? v.join('；') || '不限'
        : v === ''
          ? '空'
          : `${v}${i.unit ? ` ${i.unit}` : ''}`

  watch(form, () => (error.value = ''), { deep: true })
  const reset = () => {
    form.value = { ...saved.value }
    error.value = ''
    formRef.value?.clearValidate()
  }
  const submit = async () => {
    error.value = ''
    if (!(await formRef.value?.validate().catch(() => false))) {
      error.value = '有内容填得不对，请看红字'
      return
    }
    saving.value = true
    const changes = Object.fromEntries(changed.value.map((k) => [k, form.value[k]]))
    try {
      await props.save(changes)
      saved.value = { ...saved.value, ...changes }
      ElMessage.success(`已保存 ${Object.keys(changes).length} 处修改`)
    } catch (e) {
      error.value = `没保存成功：${e instanceof Error ? e.message : '请稍后再试'}。填的内容还在`
    } finally {
      saving.value = false
    }
  }

  onBeforeRouteLeave(async () => {
    if (!changed.value.length) return true
    return ElMessageBox.confirm(
      `改了 ${changed.value.length} 处还没保存，离开就没有了。`,
      '还没保存',
      {
        confirmButtonText: '不保存，离开',
        cancelButtonText: '留下继续改',
        // 地址变化时默认会自动关掉弹窗，这里要等用户选
        closeOnHashChange: false,
        type: 'warning'
      }
    ).then(
      () => true,
      () => false
    )
  })
</script>

<style scoped lang="scss">
  .form-page {
    max-width: 960px;
    padding-bottom: 20px;
  }
  header {
    display: flex;
    flex-wrap: wrap;
    gap: 0 12px;
    align-items: baseline;
    margin-bottom: 12px;
  }
  h1 {
    font-size: var(--text-page);
    font-weight: 600;
    line-height: 1.4;
    color: var(--title);
  }
  header p,
  .note {
    margin-top: 2px;
    font-size: var(--text-main);
    color: var(--muted);
  }
  h2 {
    font-size: var(--text-block);
    font-weight: 600;
    color: var(--title);
  }
  .el-card {
    margin-bottom: 12px;
  }
  .grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
    gap: 4px 24px;
    margin-top: 16px;
  }
  .help {
    width: 100%;
    min-height: 20px;
    margin-top: 4px;
    font-size: var(--text-sub);
    line-height: 20px;
    color: var(--muted);
  }
  // 校验的红字排在说明下面，不盖住说明
  .grid :deep(.el-form-item__error) {
    position: static;
  }
  .was {
    margin-right: 8px;
    color: var(--primary);
  }
  footer {
    position: sticky;
    bottom: 12px;
    z-index: 5;
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    align-items: center;
    padding: 12px 20px;
    font-size: var(--text-main);
    color: var(--title);
    background: var(--card);
    border: 1px solid var(--control-line);
    border-radius: var(--radius-card);
    box-shadow: var(--el-box-shadow-light);
  }
  footer span {
    flex: 1;
    min-width: 180px;
  }
  footer .el-button {
    margin: 0;
  }
</style>
