<!-- 一单的依据：机审怎么说、按哪些数算的、收件人、发生过什么。待审订单和订单列表都用它 -->
<template>
  <DetailDrawer
    v-model="open"
    :title="line ? line.title || line.sku : ''"
    :sections="sections"
    :history="history"
    :index="index"
    :total="total"
    unit="单"
    @turn="(i) => emit('turn', i)"
  >
    <template v-if="order && line">
      <div class="who"
        ><ProductImage :src="line.image" :size="56" /><span
          ><CopyText :value="order.po" />，{{ order.shopName }}，{{ line.qty ?? '?' }} 件</span
        ></div
      >
      <!-- 一单几个商品：选看哪一个 -->
      <div v-if="order.lines.length > 1" class="lines">
        <button
          v-for="l in order.lines"
          :key="l.id"
          type="button"
          :class="{ on: l.id === line.id }"
          @click="lineId = l.id"
        >
          <span>{{ l.title || l.sku }}</span>
          <StatusTag v-if="l.tab && l.open" :status="l.tab" dot />
        </button>
      </div>
      <ElAlert
        v-if="said"
        :type="said.type"
        :title="said.title"
        :description="said.why"
        :closable="false"
        show-icon
      />
      <ElAlert
        v-if="line.changed"
        type="warning"
        title="你定过以后，机审的说法变了"
        :description="line.changed"
        :closable="false"
        show-icon
      />
      <ElForm v-if="needSource" class="source" @submit.prevent="saveSource">
        <ElFormItem :error="wrong">
          <ElInput
            v-model="asin"
            placeholder="例如 B0EXAMPLE1"
            maxlength="20"
            aria-label="货源 ASIN"
          >
            <template #prepend>货源 ASIN</template>
          </ElInput>
        </ElFormItem>
        <ElButton type="primary" native-type="submit" :disabled="!asin.trim()" :loading="saving"
          >存好，去采价格</ElButton
        >
        <p>这家店同一个 SKU 的其他订单也会补上，以后的新订单自动带出来。</p>
      </ElForm>
    </template>
    <template #footer><slot name="footer" :line="line" /></template>
  </DetailDrawer>
</template>

<script setup lang="ts">
  import { getOrder, setSource, type Order, type OrderDetail } from '@/api/orders'
  import CopyText from '@/components/business/copy-text/index.vue'
  import DetailDrawer, { type DetailSection } from '@/components/business/detail-drawer/index.vue'
  import StatusTag from '@/components/business/status-tag/index.vue'
  import { when } from '@/utils/when'
  import { hoursLeft, leftText, MACHINE, mainOf, profitOf, toneOf, usd } from '../data'
  import ProductImage from './product-image.vue'

  defineOptions({ name: 'OrderDrawer' })
  const props = defineProps<{ order?: Order; index: number; total: number }>()
  const emit = defineEmits<{ turn: [index: number]; changed: [] }>()
  const open = defineModel<boolean>({ required: true })

  const lineId = ref<number>()
  const line = computed(
    () =>
      props.order?.lines.find((l) => l.id === lineId.value) ?? (props.order && mainOf(props.order))
  )
  watch(
    () => props.order?.id,
    () => (lineId.value = undefined)
  )

  const said = computed(() => {
    const l = line.value
    if (!l?.machine) return undefined
    // 刚补上货源，机审还没来得及重新算
    if (l.code === 'no_source' && l.asin)
      return { type: 'info' as const, title: MACHINE.waiting, why: '正在采亚马逊的价格' }
    const type = { pass: 'success', waiting: 'info', reject: 'warning', unsure: 'warning' } as const
    return { type: type[l.machine], title: MACHINE[l.machine], why: l.reason ?? undefined }
  })

  // 收件人和发生过什么，点开了才取。列表更新时跟着更新
  const more = ref<OrderDetail>()
  watch(
    () => open.value && props.order,
    async (o) => {
      if (!o) return
      if (more.value?.id !== o.id) more.value = undefined
      const got = await getOrder(o.id).catch(() => undefined)
      if (got && got.id === props.order?.id) more.value = got
    }
  )
  const history = computed(() => more.value?.history.map((h) => ({ ...h, at: when(h.at) })))

  const sections = computed<DetailSection[]>(() => {
    const o = props.order
    const l = line.value
    if (!o || !l) return []
    const b = l.basis ?? {}
    const left = hoursLeft(o)
    const price = l.amount == null ? null : Number(l.amount)
    const cost = b.cost == null ? null : Number(b.cost)
    const profit = profitOf(price, cost)
    const to = more.value?.to
    const known = b.price !== undefined
    return [
      {
        title: '划不划算',
        items: [
          { label: '卖了多少', value: usd(price, '没读到') },
          ...(known
            ? [
                {
                  label: '亚马逊价格',
                  value: `${usd(b.price, '没采到')}${l.qty && l.qty > 1 ? ` × ${l.qty} 件` : ''}，${b.shipping == null ? '运费没采到' : Number(b.shipping) ? `运费 ${usd(b.shipping)}` : '免运费'}`
                },
                {
                  label: '采购方',
                  value: b.supplier
                    ? `${b.supplier}，汇率 ${Number(b.rate)}`
                    : b.landed
                      ? '没有匹配的'
                      : b.landed === null
                        ? '不知道运费，选不出'
                        : '前面已经不行，没往下算'
                }
              ]
            : []),
          { label: '采购成本', value: usd(cost), tone: cost == null ? 'muted' : undefined },
          {
            label: '限价',
            value: usd(b.cap),
            tone: b.cap != null && cost != null && cost > Number(b.cap) ? 'bad' : undefined
          },
          {
            label: '预计利润',
            value: `${usd(profit)}${profit == null ? '' : '（佣金按 10%）'}`,
            tone: toneOf(profit)
          }
        ]
      },
      ...(known
        ? [
            {
              title: '两边是不是同一个商品',
              items: [
                { label: '沃尔玛卖的', value: l.title ?? '没有标题' },
                { label: '亚马逊采到的', value: b.amazonTitle ?? '没采到标题' },
                {
                  label: '标题相似度',
                  value: b.similarity == null ? '比不了' : Number(b.similarity).toFixed(2),
                  tone: l.code === 'title' ? ('bad' as const) : undefined
                }
              ]
            },
            {
              title: '亚马逊那边',
              items: [
                { label: '几天送到', value: b.days == null ? '没采到' : `${b.days} 天` },
                { label: '谁发货', value: b.channel ?? '没采到' },
                { label: '卖家', value: b.seller ?? '没采到' },
                { label: '什么时候采的', value: when(l.offerSeenAt) || '以前采的' }
              ]
            }
          ]
        : []),
      {
        title: '订单',
        items: [
          {
            label: '最晚发货',
            value: `${when(o.shipBy) || '没给'}${l.open && left != null ? `，${leftText(left)}` : ''}`,
            tone: l.open && left != null && left < 12 ? 'bad' : undefined
          },
          { label: '下单时间', value: when(o.orderedAt) },
          { label: '买家订单号', value: o.customerOrderNo ?? '', copy: true },
          { label: 'SKU', value: l.sku, copy: true },
          ...(l.asin
            ? [{ label: 'ASIN', value: l.asin, href: `https://www.amazon.com/dp/${l.asin}` }]
            : []),
          ...(l.trackingNo
            ? [{ label: l.carrier ?? '运单号', value: l.trackingNo, copy: true }]
            : []),
          ...(l.cancelReason ? [{ label: '取消原因', value: l.cancelReason }] : []),
          ...(l.refund ? [{ label: '退款', value: usd(l.refund) }] : [])
        ]
      },
      ...(to
        ? [
            {
              title: '寄给谁',
              items: [
                { label: '收件人', value: to.name ?? '没有', copy: !!to.name },
                { label: '电话', value: to.phone ?? '没有', copy: !!to.phone },
                {
                  label: '地址',
                  value: [
                    to.address1,
                    to.address2,
                    to.city,
                    `${to.state ?? ''} ${to.zip ?? ''}`.trim()
                  ]
                    .filter(Boolean)
                    .join(', '),
                  copy: true
                }
              ]
            }
          ]
        : [])
    ]
  })

  /* 不知道货源的，在这里补上 */
  const asin = ref('')
  const wrong = ref('')
  const saving = ref(false)
  const needSource = computed(() => line.value?.open && !line.value.decision && !line.value.asin)
  watch(line, (now, old) => now?.id !== old?.id && ((asin.value = ''), (wrong.value = '')))
  watch(asin, () => (wrong.value = ''))
  const saveSource = async () => {
    if (!line.value || !asin.value.trim()) return
    saving.value = true
    try {
      await setSource(line.value.id, asin.value.trim())
      ElMessage.success('存好了，正在采价格')
      emit('changed')
    } catch (e) {
      wrong.value = (e as Error).message
    } finally {
      saving.value = false
    }
  }
</script>

<style scoped lang="scss">
  .who {
    display: flex;
    gap: 16px;
    align-items: center;
    font-size: var(--text-main);
    color: var(--muted);
  }
  .lines {
    display: grid;
    gap: 4px;
  }
  .lines button {
    display: flex;
    gap: 12px;
    align-items: center;
    justify-content: space-between;
    padding: 8px 12px;
    font-size: var(--text-main);
    text-align: left;
    border: 1px solid var(--line);
    border-radius: var(--radius-button);
  }
  .lines button span:first-child {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .lines .on {
    border-color: var(--primary);
  }
  .source {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 8px;
  }
  .source .el-form-item {
    flex: 1 1 240px;
    margin-bottom: 20px;
  }
  .source p {
    flex-basis: 100%;
    margin-top: -12px;
    font-size: var(--text-sub);
    color: var(--muted);
  }
</style>
