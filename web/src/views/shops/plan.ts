// 搬砖规则：定价、配送时长、数量、目标、开关合在一套里。店铺引用一套，个别项可以单独改
// 判断和后台的 server/modules/rules/rules.py 一样，两边一起改：这里查是为了马上提醒，后台查是为了保证存进去的一定是对的
import type { RuleBody } from '@/api/rules'

export type Ship = 'FBA' | 'FBM'
/** 定价的一段，几段由人加。三个数空着就是 null */
export interface Band {
  channel: Ship
  from: number | null
  /** 空着是不封顶 */
  to: number | null
  /** 百分之几 */
  rate: number | null
}
export type AmountKey =
  | 'days'
  | 'stockMax'
  | 'liveMax'
  | 'listMax'
  | 'offMax'
  | 'gmv'
  | 'orders'
  | 'restRate'
  | 'stockMin'
  | 'oosDays'
export type RuleKey =
  | 'price'
  | 'stock'
  | 'oosDelete'
  | 'autoDelete'
  | 'offPlan'
  | 'weekly'
  | 'scope'
  | 'brandOnly'
  | 'itemOnly'
  | 'review'
/** 数量里 0 是没填：配送时长必须填，其余没填就是不限 */
export type Body = { bands: Band[] } & Record<AmountKey, number> & Record<RuleKey, boolean>

/** 沃尔玛一般给每家店的商品上限，超过会整批退回 */
export const WALMART_MAX = 5000
/** 平时每晚或每天都用得上的几项，登记时也要填 */
export const AMOUNTS: {
  key: AmountKey
  label: string
  unit: string
  must?: boolean
  help: string
}[] = [
  {
    key: 'days',
    label: '配送时长',
    unit: '天',
    must: true,
    help: '亚马逊送得更慢的不上架，已经在架的库存改成 0。'
  },
  {
    key: 'stockMax',
    label: '单个商品最大库存',
    unit: '件',
    help: '亚马逊有再多，也只写这么多。不填就跟亚马逊一样。'
  },
  {
    key: 'liveMax',
    label: '产品数上限',
    unit: '个',
    help: '一家店最多放多少。不填按 5,000 个算，沃尔玛一般只给这么多。'
  },
  {
    key: 'listMax',
    label: '每日上架上限',
    unit: '个',
    help: '超过的排到第二天。不填就不限。'
  },
  {
    key: 'offMax',
    label: '每日下架上限',
    unit: '个',
    help: '超过的排到第二天。不填就不限。'
  },
  {
    key: 'gmv',
    label: '日目标销售额',
    unit: '美元',
    help: '选品按离目标还差多少，决定先补哪家店。'
  },
  { key: 'orders', label: '日目标订单量', unit: '单', help: '不填就只按空位补商品。' }
]

export interface Rule {
  key: RuleKey
  title: string
  /** 开着和关着各是什么样，页面上按现在的状态显示一句 */
  on: string
  off: string
  /** 开着时能调的一个数：前半句、数、后半句 */
  dial?: { key: AmountKey; before: string; after: string }
  /** 改了以后会怎样 */
  toOn: string
  toOff: string
}
export const RULES: { title: string; note?: string; items: Rule[] }[] = [
  {
    title: '价格和库存维护',
    note: '每天 13:00 自动重新采一遍在架商品，再改价格和库存。',
    items: [
      {
        key: 'price',
        title: '价格维护',
        on: '按亚马逊最新的价格加运费，乘上面的倍率重算，和现在卖的不一样就更新。没采到价格或运费的先不动。',
        off: '上架以后价格不再变，亚马逊涨价也不跟。',
        toOn: '下一次维护时，在架商品全部按最新成本重算一遍。',
        toOff: '亚马逊涨价以后，沃尔玛还按旧价卖，可能亏本。'
      },
      {
        key: 'stock',
        title: '库存维护',
        on: '跟着亚马逊改。缺货、送得太慢、发货方式不对的，库存改成 0，恢复了再改回来。',
        off: '上架以后库存不再变，亚马逊没货了沃尔玛还在卖。',
        dial: { key: 'stockMin', before: '亚马逊少于', after: '件就改成 0' },
        toOn: '下一次维护时，在架商品的库存全部按亚马逊的重写一遍。',
        toOff: '亚马逊没货的商品还会卖出去，要你去取消订单。'
      }
    ]
  },
  {
    title: '下架和删除',
    items: [
      {
        key: 'oosDelete',
        title: '断货太久自动删除',
        on: '亚马逊一直没货的，从沃尔玛删除，腾出位置。',
        off: '断货的一直留着，库存是 0。',
        dial: { key: 'oosDays', before: '连续', after: '天没货就删' },
        toOn: '已经断货超过这个天数的，下一次维护时会删除。',
        toOff: '断货的商品会一直占着产品数。'
      },
      {
        key: 'autoDelete',
        title: '有问题的商品自动删除',
        on: '侵权、禁售这类报错，系统直接删除。',
        off: '只提醒，等你来删。',
        toOn: '以后有侵权、禁售报错的，系统直接删除。',
        toOff: '有问题的商品留在店里，越久店铺风险越大。'
      },
      {
        key: 'offPlan',
        title: '每周下架计划',
        on: '每周把退货高、过季、没人看的列出来，你确认后下架。',
        off: '退货高、过季、没人看的，系统不列出来，也不下架。',
        toOn: '下一轮开始列出要下架的商品。',
        toOff: '以后不再因为退货高、过季、没人看下架商品。'
      }
    ]
  },
  {
    title: '选品和分店',
    note: '品牌和商品只和同一个团队的店比。',
    items: [
      {
        key: 'weekly',
        title: '每周选品补货',
        on: '系统每周算缺口、找商品、出预览，你确认后上架。',
        off: '只上你给的商品，系统不主动找。',
        toOn: '下一轮选品开始算这些店的缺口。',
        toOff: '下一轮选品跳过这些店。已经确认的照常上架。'
      },
      {
        key: 'scope',
        title: '只做经营范围内的商品',
        on: '带电、化学品、儿童、食品药品、刀具、大牌不上，拿不准的等你定。',
        off: '不看经营范围，审核通过就能上。',
        toOn: '以后导入和找到的商品都先看经营范围。已经在架的不动。',
        toOff: '以后只看审核结果。'
      },
      {
        key: 'brandOnly',
        title: '一个品牌只归一家店',
        on: '品牌归了一家店，其他店就不再上这个品牌。',
        off: '几家店可以上同一个品牌。',
        toOn: '已经在几家店同时卖的品牌不会自动下架，列成清单给你定归哪家店。',
        toOff: '以后分店铺时不再看品牌归谁。'
      },
      {
        key: 'itemOnly',
        title: '一个商品只在一家店',
        on: '有一家店在卖，其他店就不再上。',
        off: '几家店可以上同一个商品。',
        toOn: '已经在几家店同时卖的商品不会自动下架，列成清单给你定留哪家店。',
        toOff: '以后分店铺时不再看别的店有没有这个商品。'
      }
    ]
  },
  {
    title: '订单',
    items: [
      {
        key: 'review',
        title: '机审拿不准的由用户看',
        on: '机审拿不准的订单进待审订单，由用户看。',
        off: '只过机审。拿不准的不进待审订单，只在订单列表里标出来。',
        toOn: '从下一次机审开始，拿不准的订单进待审订单，由用户看。',
        toOff: '以后拿不准的只在订单列表里标出来。已经在待审订单里的不变。'
      }
    ]
  }
]
export const ALL_RULES = RULES.flatMap((r) => r.items)
/** 品牌只归一家店时，商品去重一定开着 */
export const covered = (b: Body, k: RuleKey) => k === 'itemOnly' && b.brandOnly
export const COVERED = '上面已经让一个品牌只归一家店，同一个商品自然也不会重复。'
/** 不在规则里做开关的，哪家店都一样 */
export const ALWAYS = [
  '上架前都要审核：黑名单和沃尔玛禁售政策不通过的，不能上',
  '同一家店里，同一个商品只上一次',
  '填了代理的店只走代理，连不上就停，不改成直连'
]

/** [从, 到, 倍率]，几段都行 */
type Row = [number, number | null, number]
export const bandsOf = (fba: Row[], fbm: Row[]): Band[] => [
  ...fba.map(([from, to, rate]) => ({ channel: 'FBA' as const, from, to, rate })),
  ...fbm.map(([from, to, rate]) => ({ channel: 'FBM' as const, from, to, rate }))
]
/** 新写一套时先放一行示例（数是用户给的），给人照着改 */
const SAMPLE = () => bandsOf([[30, 70, 130]], [[30, 120, 120]])
/** 以前没卖这种货，刚勾上时也给一行示例 */
export const sampleOf = (c: Ship) => SAMPLE().filter((x) => x.channel === c)
/** 按价格从低到高排好 */
const tidy = (list: Band[]) =>
  [...list].sort((a, b) => a.channel.localeCompare(b.channel) || (a.from ?? 0) - (b.from ?? 0))
/** 新写一套时的样子：定价放示例，配送时长空着，开关按现在常用的开好 */
export const blank = (): Body => ({
  bands: SAMPLE(),
  days: 0,
  stockMax: 0,
  liveMax: 0,
  listMax: 0,
  offMax: 0,
  gmv: 0,
  orders: 0,
  restRate: 300,
  stockMin: 5,
  oosDays: 15,
  ...(Object.fromEntries(ALL_RULES.map((r) => [r.key, true])) as Record<RuleKey, boolean>)
})
export const KEYS = Object.keys(blank()) as (keyof Body)[]
export const copyBody = (b: Body): Body => ({
  ...(Object.fromEntries(KEYS.map((k) => [k, b[k]])) as unknown as Body),
  bands: tidy(b.bands.map((x) => ({ ...x })))
})
const text = (b: Body, k: keyof Body) => JSON.stringify(k === 'bands' ? tidy(b.bands) : b[k])
const same = (a: Body, b: Body, k: keyof Body) => text(a, k) === text(b, k)
export const diffKeys = (a: Body, b: Body) => KEYS.filter((k) => !same(a, b, k))
export const keyLabel = (k: keyof Body) =>
  k === 'bands'
    ? '定价'
    : (AMOUNTS.find((a) => a.key === k)?.label ??
      ALL_RULES.find((r) => r.key === k)?.title ??
      {
        restRate: '其他价格的倍率',
        stockMin: '少于几件改成 0',
        oosDays: '断货几天删除'
      }[k as string]!)
export const amountText = (k: AmountKey, v: number) => {
  const a = AMOUNTS.find((x) => x.key === k)
  if (a)
    return v ? (k === 'gmv' ? `$${v.toLocaleString()}` : `${v.toLocaleString()} ${a.unit}`) : '没填'
  return `${v}${{ restRate: '%', stockMin: ' 件', oosDays: ' 天' }[k as string]}`
}
const numberOf = (v: string | number | null | undefined) => (v == null ? 0 : Number(v))
/** 后台给的换成页面上填的：金额从文字变成数，空着的数量变成 0。缺的项用默认的 */
export const toBody = (r: Partial<RuleBody>): Body => {
  const plain = Object.fromEntries(
    Object.entries(r)
      .filter(([k]) => k !== 'bands')
      .map(([k, v]) => [k, typeof v === 'boolean' ? v : numberOf(v as string | number | null)])
  )
  return {
    ...blank(),
    ...plain,
    bands: tidy(
      (r.bands ?? []).map((b) => ({
        channel: b.channel,
        from: Number(b.from),
        to: b.to == null ? null : Number(b.to),
        rate: b.rate
      }))
    )
  }
}
/** 填好的换回后台要的。先用 badOf 查过再调 */
export const fromBody = (b: Body): RuleBody => {
  const { bands, gmv, restRate, stockMin, oosDays, ...rest } = copyBody(b)
  const orNull = (n: number) => n || null
  return {
    ...rest,
    bands: bands.map((x) => ({
      channel: x.channel,
      from: String(x.from),
      to: x.to == null ? null : String(x.to),
      rate: x.rate!
    })),
    days: orNull(rest.days),
    stockMax: orNull(rest.stockMax),
    liveMax: orNull(rest.liveMax),
    listMax: orNull(rest.listMax),
    offMax: orNull(rest.offMax),
    orders: orNull(rest.orders),
    gmv: gmv ? String(gmv) : null,
    restRate,
    stockMin,
    oosDays
  }
}
/** 和那一套不一样的几项。没有那一套，就是全部 */
export const ownOf = (base: Body | undefined, b: Body): Partial<RuleBody> => {
  const all = fromBody(b)
  return base ? Object.fromEntries(diffKeys(base, b).map((k) => [k, all[k]])) : all
}
const done = (b: Band) => b.from != null && !!b.rate
/** 必填的还差什么。只看这家店卖的那几种货的倍率 */
export const missOf = (b: Body, ships: Ship[]) => [
  ...(ships.some((c) => !b.bands.some((x) => x.channel === c && done(x))) ? ['定价'] : []),
  ...(b.days ? [] : ['配送时长'])
]
/** 定价哪里不对；没有就是空 */
export const badBands = (b: Body, ships: Ship[]) => {
  for (const c of ships) {
    const list = tidy(b.bands).filter((x) => x.channel === c)
    if (!list.length) return `${c} 还没有价格区间`
    if (!list.every(done)) return `${c} 有一段没填完`
    const flip = list.find((x) => x.to != null && x.to <= x.from!)
    if (flip) return `${bandName(flip)}，后面的数要比前面大`
    const over = list.find((x, i) => i && (list[i - 1].to ?? Infinity) > x.from!)
    if (over) return `${bandName(list[list.indexOf(over) - 1])} 和 ${bandName(over)} 重叠了`
    if (list.some((x) => x.rate! < 100 || x.rate! > 1000))
      return `${c} 的倍率要在 100% 到 1000% 之间`
  }
  return b.restRate >= 100 && b.restRate <= 1000 ? '' : '其他价格的倍率要在 100% 到 1000% 之间'
}
/** 填得不对的地方；没有就是空 */
export const badOf = (b: Body, ships: Ship[]) => {
  const wrong = badBands(b, ships)
  if (wrong) return wrong
  if (b.days > 30) return '配送时长最多填 30 天'
  if (b.stock && !(b.stockMin >= 1)) return '少于几件改成 0，至少填 1'
  if (b.oosDelete && !(b.oosDays >= 1)) return '断货几天删除，至少填 1'
  return ''
}
export const rangeText = (b: Band) =>
  b.to == null ? `$${b.from ?? ''} 以上` : `$${b.from ?? ''} 到 $${b.to}`
const bandName = (b: Band) => `${b.channel} ${rangeText(b)}`
/** 一种货的定价写成一句 */
export const bandsText = (b: Body, c: Ship) =>
  `${c} ${b.bands
    .filter((x) => x.channel === c)
    .map((x) => `${rangeText(x)} ${x.rate}%`)
    .join('，')}`
/** 同样的一段只改了倍率，还是新加、删掉的 */
export const twin = (list: Band[], b: Band) =>
  list.find((x) => x.channel === b.channel && x.from === b.from && x.to === b.to)
/** 改了哪几项、每一项改了什么。保存前给人看 */
export const changesOf = (old: Body, b: Body): { key: keyof Body; what: string }[] =>
  diffKeys(old, b).flatMap((k) => {
    const say = (what: string) => ({ key: k, what })
    if (k === 'bands')
      return [
        ...old.bands
          .filter((o) => !twin(b.bands, o))
          .map((o) => say(`删掉 ${bandName(o)}（${o.rate}%）`)),
        ...b.bands.flatMap((x) => {
          const o = twin(old.bands, x)
          return !o
            ? [say(`加上 ${bandName(x)}，倍率 ${x.rate}%`)]
            : o.rate === x.rate
              ? []
              : [say(`${bandName(x)} 的倍率从 ${o.rate}% 改成 ${x.rate}%`)]
        })
      ]
    if (typeof b[k] === 'boolean') return [say(`${b[k] ? '打开' : '关闭'}“${keyLabel(k)}”`)]
    const n = k as AmountKey
    return [say(`${keyLabel(k)}从 ${amountText(n, old[n])} 改成 ${amountText(n, b[n])}`)]
  })
/** 改了这一项以后会怎样；一看就懂的不写 */
export const effectOf = (old: Body, b: Body, k: keyof Body): string => {
  const rule = ALL_RULES.find((r) => r.key === k)
  if (rule) return b[rule.key] ? rule.toOn : rule.toOff
  switch (k) {
    case 'bands':
    case 'restRate':
      return b.price
        ? '新上架的马上按新倍率。已经在架的，下一次 13:00 维护时改。'
        : '价格维护关着，已经在架的不改，只有新上架的按新倍率。'
    case 'days':
      return !b.stock
        ? '库存维护关着，已经在架的不变，只影响以后上架的。'
        : b.days < old.days || !old.days
          ? `在架商品里送得比 ${b.days} 天慢的，下一次维护时库存改成 0。`
          : '因为送得慢停卖、现在符合的，下一次维护时重新开卖。'
    case 'stockMax':
      return b.stockMax
        ? `亚马逊库存更多的，下一次维护时也只写 ${b.stockMax} 件。`
        : '下一次维护时，亚马逊有多少写多少。'
    case 'liveMax':
      return '已经超过的不下架，只是不再上新。'
    case 'stockMin':
      return `下一次维护时，亚马逊少于 ${b.stockMin} 件的，库存改成 0。`
    case 'oosDays':
      return `下一次维护时，连续 ${b.oosDays} 天没货的会删除。`
    default:
      return ''
  }
}
