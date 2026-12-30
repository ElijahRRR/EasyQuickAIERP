"""机审：这一单能不能买。纯计算，不碰数据库和平台。

规则是用户在旧系统里定下来的（WalmartAPI-Contral 的 services/order_audit.py），
顺序就是优先级，数字一个没改。换掉的只有写法：金额用 Decimal，原因写成一句人话。

给不出确定答案的一律“拿不准”，绝不当成通过。没采到是空，不当成 0：
运费没采到却当成免运费，成本就算小了，本该拒的单会被放过去，而且哪里都不报错。
"""

import re
from dataclasses import dataclass, field
from datetime import datetime
from decimal import ROUND_HALF_EVEN, Decimal
from difflib import SequenceMatcher
from typing import Any, Literal

from pydantic import Field, field_validator

from server.core.errors import UserError
from server.core.schema import Model

Said = Literal["pass", "reject", "unsure", "waiting"]
Channel = Literal["FBA", "FBM"]


class Supplier(Model):
    """采购方：接哪种货、哪一段到手成本、按什么汇率算。"""

    name: str = Field(min_length=1, max_length=60)
    channel: Channel
    from_: Decimal = Field(default=Decimal(0), alias="from", ge=0)
    #: 空着是不封顶
    to: Decimal | None = None
    rate: Decimal = Field(gt=0, le=100)
    on: bool = True


class OrderRules(Model):
    """审核设置。数是现在用的，页面上能改。"""

    suppliers: list[Supplier] = Field(default_factory=list, max_length=200)
    #: 黑名单邮编，都是 5 位
    zips: list[str] = Field(default_factory=list, max_length=20000)
    #: 限价 = 商品金额乘它
    cap_rate: Decimal = Field(default=Decimal("0.75"), gt=0, le=2)
    #: 采购成本的税费系数
    tax_rate: Decimal = Field(default=Decimal("1.08"), ge=1, le=2)
    #: 满几天就建议拒绝
    max_days: int = Field(default=9, ge=1, le=60)
    min_similarity: Decimal = Field(default=Decimal("0.9"), ge=0, le=1)

    @field_validator("zips")
    @classmethod
    def tidy(cls, v: list[str]) -> list[str]:
        bad = [z for z in v if not zip5(z)]
        if bad:
            raise ValueError(f"“{bad[0]}”不是 5 位邮编")
        return sorted({zip5(z) for z in v})


def check(r: OrderRules) -> None:
    for s in r.suppliers:
        if s.to is not None and s.to < s.from_:
            raise UserError(
                "bad_supplier", f"{s.name}的价格区间，后面的数要比前面大", field="suppliers"
            )


@dataclass(frozen=True)
class Line:
    """订单这一边的。"""

    zip: str | None
    asin: str | None
    sku: str
    title: str | None
    qty: int | None
    amount: Decimal | None


@dataclass(frozen=True)
class Offer:
    """亚马逊这一边的：这个商品送到这个邮编，现在什么价、几天到。"""

    title: str | None = None
    price: Decimal | None = None
    shipping: Decimal | None = None
    days: int | None = None
    channel: str | None = None
    seller: str | None = None
    availability: str | None = None
    seen_at: datetime | None = None


@dataclass
class Verdict:
    said: Said
    code: str
    reason: str
    basis: dict[str, Any] = field(default_factory=dict)
    #: 再采一次能不能解决。没有采购方、标题不像这类，再采也一样，不白采
    again: bool = False


#: 审单只有几个小时能等。这几种在这段时间里再采多少次都一样，直接建议拒绝
DEAD = {
    "gone": "亚马逊上没有这个商品了",
    "variant": "亚马逊打开的是同款的另一个规格，拿不到这一个的价格",
    "parse_error": "亚马逊的页面打开了，但读不出内容",
    "server_reject": "采到的内容不合理，不能用",
}
_NO_OFFER = {
    "unavailable": "亚马逊上暂时不卖",
    "no_buybox": "亚马逊上没有默认卖家",
    "out_of_stock": "亚马逊缺货",
}


def zip5(v: str | None) -> str:
    """'60606-6771' 是 '60606'。取不出 5 位就是空。"""
    digits = re.sub(r"\D", "", v or "")
    return digits[:5] if len(digits) >= 5 else ""


def similarity(a: str | None, b: str | None) -> Decimal | None:
    """两个标题有多像，0 到 1。有一边没有标题就是空，那和“完全不像”是两回事。"""
    x, y = _plain(a), _plain(b)
    if not x or not y:
        return None
    return Decimal(str(round(SequenceMatcher(None, x, y).ratio(), 4)))


def _plain(v: str | None) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", (v or "").strip().casefold())).strip()


def landed(o: Offer) -> Decimal | None:
    """到手成本 = 单价加运费。选采购方按它，不按单价，也不按沃尔玛卖多少。"""
    return None if o.price is None or o.shipping is None else o.price + o.shipping


def supplier_for(rules: OrderRules, channel: str | None, price: Decimal) -> Supplier | None:
    """几个都接，取汇率最低的。两头的数都算在区间里。"""
    fit = [
        s
        for s in rules.suppliers
        if s.on and s.channel == channel and s.from_ <= price and (s.to is None or price <= s.to)
    ]
    return min(fit, key=lambda s: s.rate) if fit else None


def _cents(v: Decimal) -> Decimal:
    return v.quantize(Decimal("0.01"), ROUND_HALF_EVEN)


def judge(line: Line, offer: Offer | None, rules: OrderRules, failed: str | None = None) -> Verdict:
    """offer 空着是还没采到；failed 是上一次为什么没采到。"""
    cap = None if line.amount is None else _cents(line.amount * rules.cap_rate)
    where = zip5(line.zip)
    basis: dict[str, Any] = {
        "zip": where,
        "asin": line.asin,
        "qty": line.qty,
        "amount": line.amount,
        "cap": cap,
    }

    if where and where in set(rules.zips):
        return Verdict("reject", "zip_blocked", f"收件邮编 {where} 在黑名单里", basis)
    if not where:
        return Verdict("unsure", "no_zip", "收件邮编不满 5 位，没法按邮编采价格", basis)
    if not line.asin:
        return Verdict("unsure", "no_source", f"不知道 {line.sku} 的货源是哪个亚马逊商品", basis)
    if failed in DEAD:
        return Verdict("reject", "dead", DEAD[failed], basis | {"failed": failed})
    if offer is None:
        return Verdict("waiting", "waiting", "正在采亚马逊的价格", basis, again=True)

    basis |= {
        "amazonTitle": offer.title,
        "price": offer.price,
        "shipping": offer.shipping,
        "days": offer.days,
        "channel": offer.channel,
        "seller": offer.seller,
    }
    missing = [
        name
        for name, v in (
            ("价格", offer.price),
            ("发货方式", offer.channel),
            ("配送时长", offer.days),
        )
        if v is None
    ]
    if missing:
        # 页面采到了，只是现在没人卖，价格和几天到本来就没有，不是采集出了错
        why = _NO_OFFER.get(offer.availability or "")
        if why:
            return Verdict("unsure", "no_offer", f"{why}，看不到价格，会再采", basis, again=True)
        return Verdict(
            "unsure", "missing", f"没采到{'、'.join(missing)}，会再采", basis, again=True
        )
    assert offer.days is not None

    like = similarity(line.title, offer.title)
    basis["similarity"] = like
    doubt = None
    if like is None:
        doubt = "有一边没有标题，比不了是不是同一个商品"
    elif like < rules.min_similarity:
        short = _cents(like)  # 0.8967 写成 0.90 就看不懂为什么低于 0.9，这时写全
        shown = short if short < rules.min_similarity else like
        doubt = f"两边标题相似度 {shown}，低于 {rules.min_similarity.normalize()}"

    def out(said: Said, code: str, reason: str, *, again: bool = False) -> Verdict:
        """商品都可能不是同一个，算出来的“通过”“拒绝”就不作数；但照样算完，给人参考。"""
        if doubt:
            return Verdict("unsure", "title", f"{doubt}。{reason}，仅供参考", basis, again)
        return Verdict(said, code, reason, basis, again)

    if offer.days >= rules.max_days:
        return out("reject", "slow", f"要 {offer.days} 天才送到，满 {rules.max_days} 天就不买")
    total = landed(offer)
    basis["landed"] = total
    if total is None:
        return out("unsure", "no_shipping", "没采到运费，算不出成本，会再采", again=True)
    who = supplier_for(rules, offer.channel, total)
    if who is None:
        return out("unsure", "no_supplier", f"没有采购方接 {offer.channel}、到手成本 ${total} 的货")
    basis |= {"supplier": who.name, "rate": who.rate}
    if cap is None or line.qty is None:
        return out("unsure", "no_amount", "订单里没有商品金额或数量，算不出限价")
    assert offer.price is not None
    assert offer.shipping is not None
    cost = _cents((offer.price * line.qty * who.rate + offer.shipping) * rules.tax_rate)
    basis["cost"] = cost
    if cost > cap:
        return out("reject", "over_cap", f"成本 ${cost}，超过限价 ${cap}")
    return out("pass", "ok", f"成本 ${cost}，没超过限价 ${cap}")
