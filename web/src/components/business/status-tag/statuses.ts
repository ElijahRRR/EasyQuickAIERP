export type Tone = 'success' | 'primary' | 'warning' | 'danger' | 'info'

/**
 * 每个状态的写法和颜色只在这里定一次，页面里只写状态名。
 * 颜色看“我要做什么”：绿=不用管，蓝=等着，橙=去处理，红=去查看，灰=不用管（没启动）。
 */
export const STATUS = {
  // 审核
  decide: { text: '等你决定', tone: 'warning' },
  reject: { text: '建议拒绝', tone: 'warning' },
  waiting: { text: '等资料', tone: 'primary' },
  pass: { text: '通过', tone: 'success' },
  skipped: { text: '没启动', tone: 'info' },
  // 提交给沃尔玛
  submitted: { text: '等沃尔玛结果', tone: 'primary' },
  overdue: { text: '超过 1 天没结果', tone: 'warning' },
  done: { text: '成功', tone: 'success' },
  failed: { text: '失败', tone: 'danger' },
  // 商品
  selling: { text: '在卖', tone: 'success' },
  ready: { text: '可以上架', tone: 'primary' },
  auditing: { text: '等审核', tone: 'primary' },
  blocked: { text: '不能上架', tone: 'info' },
  paused: { text: '已停用', tone: 'info' },
  queued: { text: '待上架', tone: 'primary' },
  problem: { text: '有问题', tone: 'warning' },
  // 有问题的商品，接下来会怎样
  willdel: { text: '会自动删除', tone: 'danger' },
  retrying: { text: '会自动再试', tone: 'primary' },
  holding: { text: '等沃尔玛上线', tone: 'primary' },
  fixing: { text: '等你改标题', tone: 'warning' },
  kept: { text: '你说先不删', tone: 'info' },
  // 采集：一个 ASIN 的结果
  gotwait: { text: '排队中', tone: 'info' },
  gotdoing: { text: '正在采', tone: 'primary' },
  gotagain: { text: '等着再试', tone: 'primary' },
  gotok: { text: '采到了', tone: 'success' },
  gotpart: { text: '缺资料', tone: 'warning' },
  gotfail: { text: '没采到', tone: 'danger' },
  gotgone: { text: '亚马逊没有', tone: 'info' },
  // 订单
  toconfirm: { text: '待确认', tone: 'warning' },
  toship: { text: '待发货', tone: 'warning' },
  shipped: { text: '已发货', tone: 'primary' },
  delivered: { text: '已送达', tone: 'success' },
  returned: { text: '有售后', tone: 'warning' },
  cancelled: { text: '已取消', tone: 'info' },
  // 自动任务
  scheduled: { text: '还没到时间', tone: 'info' },
  running: { text: '正在跑', tone: 'primary' },
  collecting: { text: '采集中', tone: 'primary' },
  // 店铺：三件事分开看，不合成一个状态
  shopdraft: { text: '登记中', tone: 'warning' },
  shopclosed: { text: '已解绑', tone: 'info' },
  shopon: { text: '启用', tone: 'success' },
  shopoff: { text: '停用', tone: 'info' },
  linked: { text: '连接正常', tone: 'success' },
  linkdown: { text: '连不上', tone: 'danger' },
  keybad: { text: '凭证失效', tone: 'danger' },
  untested: { text: '还没测试', tone: 'warning' },
  active: { text: '正常', tone: 'success' },
  suspended: { text: '被暂停', tone: 'warning' },
  terminated: { text: '已终止', tone: 'info' },
  unsure: { text: '还没确认', tone: 'info' }
} satisfies Record<string, { text: string; tone: Tone }>

export type Status = keyof typeof STATUS
