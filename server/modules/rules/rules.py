"""搬砖规则：定价、配送时长、数量、开关合在一套里。

判断和页面上的一样（web 里的 views/shops/plan.ts），两边都查：页面查是为了马上提醒，
这里查是为了保证存进去的一定是对的。
"""

from decimal import Decimal
from typing import Any, Literal

from pydantic import Field

from server.core.errors import UserError
from server.core.schema import Model, read_form

Channel = Literal["FBA", "FBM"]
MAX_DAYS = 30


class Band(Model):
    """到手成本落在这一段，售价就是成本乘以 rate%。to 空着是不封顶。"""

    channel: Channel
    from_: Decimal = Field(alias="from", ge=0)
    to: Decimal | None = None
    rate: int = Field(ge=100, le=1000)

    @property
    def label(self) -> str:
        upper = f"到 ${self.to}" if self.to is not None else "以上"
        return f"{self.channel} ${self.from_} {upper}"


class HaulRule(Model):
    """数量空着是没填：配送时长必填，其余没填就是不限。"""

    bands: list[Band] = Field(default_factory=list)
    days: int | None = Field(default=None, ge=1, le=MAX_DAYS)
    stock_max: int | None = Field(default=None, ge=1)
    live_max: int | None = Field(default=None, ge=1)
    list_max: int | None = Field(default=None, ge=0)
    off_max: int | None = Field(default=None, ge=0)
    gmv: Decimal | None = Field(default=None, ge=0)
    orders: int | None = Field(default=None, ge=0)
    #: 没写到的价格按几倍
    rest_rate: int = Field(default=300, ge=100, le=1000)
    stock_min: int = Field(default=5, ge=1)
    oos_days: int = Field(default=15, ge=1)
    # 开关
    price: bool = True
    stock: bool = True
    oos_delete: bool = True
    auto_delete: bool = True
    off_plan: bool = True
    weekly: bool = True
    scope: bool = True
    brand_only: bool = True
    item_only: bool = True
    review: bool = True


FIELDS = {f.alias or n: n for n, f in HaulRule.model_fields.items()}
LABELS = {
    "bands": "定价",
    "days": "配送时长",
    "stock_max": "单个商品最大库存",
    "live_max": "产品数上限",
    "list_max": "每日上架上限",
    "off_max": "每日下架上限",
    "gmv": "日目标销售额",
    "orders": "日目标订单量",
    "rest_rate": "其他价格的倍率",
    "stock_min": "少于几件改成 0",
    "oos_days": "断货几天删除",
    "price": "价格维护",
    "stock": "库存维护",
    "oos_delete": "断货太久自动删除",
    "auto_delete": "有问题的商品自动删除",
    "off_plan": "每周下架计划",
    "weekly": "每周选品补货",
    "scope": "只做经营范围内的商品",
    "brand_only": "一个品牌只归一家店",
    "item_only": "一个商品只在一家店",
    "review": "机审拿不准的由用户看",
}
UNITS = {
    "days": " 天",
    "stock_max": " 件",
    "live_max": " 个",
    "list_max": " 个",
    "off_max": " 个",
    "gmv": " 美元",
    "orders": " 单",
    "rest_rate": "%",
    "stock_min": " 件",
    "oos_days": " 天",
}


def check(rule: HaulRule, channels: list[Channel]) -> None:
    """不对就说哪里不对。只看这家店卖的那几种货。"""
    for c in channels:
        bands = sorted((b for b in rule.bands if b.channel == c), key=lambda b: b.from_)
        if not bands:
            raise UserError("bad_rule", f"{c} 还没有价格区间", field="bands")
        for i, b in enumerate(bands):
            if b.to is not None and b.to <= b.from_:
                raise UserError("bad_rule", f"{b.label}，后面的数要比前面大", field="bands")
            # 30 到 70、70 到 120 可以：交界的那个数算前一段
            if i and (bands[i - 1].to is None or bands[i - 1].to > b.from_):  # type: ignore[operator]
                raise UserError(
                    "bad_rule", f"{bands[i - 1].label} 和 {b.label} 重叠了", field="bands"
                )
    if rule.days is None:
        raise UserError("bad_rule", "配送时长还没填", field="days")


def merge(template: dict[str, Any] | None, own: dict[str, Any]) -> HaulRule:
    """一家店实际用的规则：先用那一套，再换上它单独改的几项。"""
    return read_form(HaulRule, {**(template or {}), **own})


def changes(old: HaulRule, new: HaulRule) -> list[str]:
    """改了什么，写进操作记录。"""
    out = []
    for name, label in LABELS.items():
        a, b = getattr(old, name), getattr(new, name)
        if a == b:
            continue
        if name == "bands":
            before = {(x.channel, x.from_, x.to): x for x in a}
            after = {(x.channel, x.from_, x.to): x for x in b}
            out += [f"删掉 {before[k].label}" for k in before if k not in after]
            out += [
                f"加上 {after[k].label}，倍率 {after[k].rate}%" for k in after if k not in before
            ]
            out += [
                f"{after[k].label} 的倍率从 {before[k].rate}% 改成 {after[k].rate}%"
                for k in after
                if k in before and before[k].rate != after[k].rate
            ]
        elif isinstance(b, bool):
            out.append(f"{'打开' if b else '关闭'}“{label}”")
        else:
            was, now = ("没填" if v is None else f"{v}{UNITS[name]}" for v in (a, b))
            out.append(f"{label}从 {was} 改成 {now}")
    return out


def price_for(rule: HaulRule, channel: Channel, cost: Decimal) -> Decimal:
    """到手成本算出售价。两段交界的数算前一段；没写到的按“其他价格的倍率”。"""
    bands = sorted((b for b in rule.bands if b.channel == channel), key=lambda b: b.from_)
    rate = next(
        (b.rate for b in bands if b.from_ <= cost and (b.to is None or cost <= b.to)),
        rule.rest_rate,
    )
    return (cost * rate / 100).quantize(Decimal("0.01"))
