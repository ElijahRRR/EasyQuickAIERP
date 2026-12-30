"""模块 orders：订单和订单行。整单的状态由数据库一处算，几个人同时改也不会算错。

订单由后台拉来；机审写结论，人写买不买，登记采购走一个函数。每一样都用真的会写它的那个账号试。
"""
# ruff: noqa: E501

import time

from tests.schema.harness import (
    Tx,
    bad_values,
    boss,
    check,
    conn,
    done,
    fails,
    isolated,
    one,
    owner,
    pretend,
    products,
    rights,
    rows,
    together,
    two_teams,
    web,
    worker,
)

two_teams()
products(5)

# ===== 整单走到哪一步 =====
o = one(worker, 1, "insert into orders.orders(team_id,shop_id,po) values (1,1,'P1') returning id")


def order(po, *lines, days=0):
    x = one(
        worker,
        1,
        "insert into orders.orders(team_id,shop_id,po,ordered_at) values (1,1,%s,now()-%s*interval '1 day') returning id",
        (po, days),
    )
    for i, (price, verdict, st) in enumerate(lines):
        one(
            worker,
            1,
            "insert into orders.order_lines(team_id,order_id,line_no,sku,qty,goods_cents,verdict,status) values (1,%s,%s,'s',1,%s,%s,%s)",
            (x, str(i + 1), price, verdict, st),
        )
    one(web, 1, "select orders.recalc_orders(array[%s]::bigint[])", (x,))
    with Tx(web, 1) as k:
        return k.execute(
            "select status, stage, total_cents from orders.orders where id=%s", (x,)
        ).fetchone()


NAMES = ("n_decide", "n_unsure", "n_waiting", "n_cancel", "n_buy", "n_placed")


def counts(po):
    """这一单里，几行要你定、机器拿不准、在审、要取消、要买、等单号。只写不是 0 的。"""
    got = rows(web, 1, f"select {','.join(NAMES)} from orders.orders where po=%s", (po,))[0]
    return {k[2:]: v for k, v in zip(NAMES, got, strict=True) if v}


def change(po, line, what, c=web):
    """改一行，同一个事务里重算这一单，返回写在列表上的那个词。人定的用网页改，平台和机器说的用后台改。"""
    with Tx(c, 1) as k:
        x = k.execute("select id from orders.orders where po=%s", (po,)).fetchone()[0]
        k.execute("select orders.lock_orders(array[%s]::bigint[])", (x,))
        k.execute(
            f"update orders.order_lines set {what} where order_id=%s and line_no=%s", (x, line)
        )
        k.execute("select orders.recalc_orders(array[%s]::bigint[])", (x,))
        return k.execute("select stage from orders.orders where id=%s", (x,)).fetchone()[0]


BUY = "select orders.put_bought(%s::bigint[],%s::integer[])"


def line(po, no):
    return one(
        web,
        1,
        "select l.id from orders.order_lines l join orders.orders o on o.id=l.order_id where o.po=%s and l.line_no=%s",
        (po, no),
    )


def bought(po, no, n=1):
    """登记采购，返回写在列表上的那个词。"""
    one(web, 1, BUY, ([line(po, no)], [n]))
    return one(web, 1, "select stage from orders.orders where po=%s", (po,))


check(
    "有一行还没审过，算“在审”，不当成要买",
    order("Q1", (1000, None, "created"), (500, "waiting", "created"))
    == ("created", "waiting", 1500)
    and counts("Q1") == {"waiting": 2},
)
check(
    "一行在审、一行要买：两个标签里都有，要买的那件不用等另一件",
    order("Q21", (1000, "pass", "created"), (500, "waiting", "created")) == ("created", "buy", 1500)
    and counts("Q21") == {"waiting": 1, "buy": 1},
    counts("Q21"),
)
check(
    "有一行没拿到价，整单金额是空，不是偏小的数",
    order("Q2", (1000, "pass", "created"), (None, "pass", "created")) == ("created", "buy", None),
)
check(
    "取消的行不算金额，也不用审",
    order("Q3", (1000, "pass", "acknowledged"), (None, None, "cancelled"))
    == ("acknowledged", "buy", 1000),
)
check(
    "机审通过、还没发货的，进“要买”",
    order("Q10", (1000, "pass", "created")) == ("created", "buy", 1000),
)
check(
    "发了一半的单，整单算没发的那一半，不会从“待发货”里消失",
    order("Q11", (1000, "pass", "shipped"), (500, "pass", "acknowledged"))
    == ("acknowledged", "buy", 1500),
)
order("Q12", (1000, "pass", "created"), (500, "unsure", "created"))
check(
    "两件一单，一件买、一件不买：“要买”和“要取消”里都有它，谁也不等谁",
    change("Q12", "2", "decision='rejected'") == "buy" and counts("Q12") == {"cancel": 1, "buy": 1},
    counts("Q12"),
)
check(
    "要买的那件登记了采购，另一件还在“要取消”",
    bought("Q12", "1") == "cancel" and counts("Q12") == {"cancel": 1, "placed": 1},
    counts("Q12"),
)
check(
    "沃尔玛那边取消了那一件，它就从“要取消”里消失",
    change("Q12", "2", "status='cancelled'", worker) == "placed" and counts("Q12") == {"placed": 1},
    counts("Q12"),
)
check(
    "送达和退款各一行，算送达",
    order("Q13", (1000, None, "refund"), (500, None, "delivered")) == ("delivered", "closed", 1500),
)
check(
    "已经发货的不用再审，算在路上；全取消才算取消，算了结",
    order("Q4", (1000, None, "shipped")) == ("shipped", "moving", 1000)
    and order("Q5", (1000, None, "cancelled")) == ("cancelled", "closed", None),
)
check(
    "刚拉到的新单，就算漏写了“等着审”，也在“在审”里看得到",
    order("Q14", (1000, None, "created")) == ("created", "waiting", 1000),
)
check(
    "启用店铺时拉回来的老单，从来没审过的，只在“全部”里",
    order("Q15", (1000, None, "created"), days=40) == ("created", None, 1000)
    and counts("Q15") == {},
)
check(
    "已经在等着审的，过了几天也不会从“在审”消失",
    order("Q16", (1000, "waiting", "created"), days=9) == ("created", "waiting", 1000),
)
check(
    "老单里只要有一行审过，整单就留着，没审的那行算在审",
    order("Q17", (1000, "pass", "created"), (500, None, "created"), days=9)
    == ("created", "buy", 1500)
    and counts("Q17") == {"waiting": 1, "buy": 1},
)
check(
    "两行一个待发一个已发，整单算待发",
    order("Q6", (1000, "pass", "acknowledged"), (500, "pass", "shipped"))
    == ("acknowledged", "buy", 1500),
)
check(
    "机器说不买、人还没定：进“要你定”，不进“要取消”",
    order("Q7", (1000, "reject", "created")) == ("created", "decide", 1000)
    and counts("Q7") == {"decide": 1},
    counts("Q7"),
)
check(
    "人定了不买，才进“要取消”",
    change("Q7", "1", "decision='rejected'") == "cancel" and counts("Q7") == {"cancel": 1},
)
check(
    "人改成买，就从“要取消”回到“要买”",
    change("Q7", "1", "decision='approved'") == "buy" and counts("Q7") == {"buy": 1},
)
check(
    "退款、送达的不用再审，算了结",
    order("Q8", (1000, None, "refund"))[1] == "closed"
    and order("Q9", (1000, None, "delivered"))[1] == "closed",
)
q = one(worker, 1, "insert into orders.orders(team_id,shop_id,po) values (1,1,'QT') returning id")
one(
    worker,
    1,
    "insert into orders.order_lines(team_id,order_id,line_no,sku,qty,goods_cents,verdict) values (1,%s,'1','s',3,700,'unsure')",
    (q,),
)
one(web, 1, "update orders.order_lines set decision='approved' where order_id=%s", (q,))
check(
    "金额是整行的，买 3 件不再乘 3；人定了买，就算要买",
    one(web, 1, "select orders.recalc_orders(array[%s]::bigint[])", (q,)) == 1
    and one(
        web,
        1,
        "select (total_cents, stage, version)::text from orders.orders where id=%s",
        (q,),
    )
    == "(700,buy,1)",
)
check(
    "没变就不写，版本号不动",
    one(web, 1, "select orders.recalc_orders(array[%s]::bigint[])", (q,)) == 0,
)
check(
    "没有下单时间，按首次见到的时间排",
    one(web, 1, "select sort_at=first_seen_at from orders.orders where id=%s", (q,)),
)

# ===== 登记了采购以后 =====
AT = "select bought_at from orders.order_lines where id=%s"
ql = line("QT", "1")
check(
    "要 3 件只买了 2 件：不算买够，还在“要买”",
    bought("QT", "1", 2) == "buy" and one(web, 1, AT, (ql,)) is None,
)
check(
    "又买了 1 件，够数了，从“要买”到“等单号”",
    bought("QT", "1", 3) == "placed" and one(web, 1, AT, (ql,)) is not None,
)
at3 = one(web, 1, AT, (ql,))
check(
    "买多了也算够；已经写过的那一刻不变，没变的不写",
    bought("QT", "1", 4) == "placed"
    and one(web, 1, AT, (ql,)) == at3
    and one(web, 1, BUY, ([ql], [4])) == 0,
)
check(
    "退掉一件又不够了，回到“要买”",
    bought("QT", "1", 2) == "buy" and one(web, 1, AT, (ql,)) is None,
)
check("一件都没买的，不算够", bought("QT", "1", 0) == "buy")
one(worker, 1, "update orders.order_lines set qty=null where id=%s", (ql,))
check(
    "沃尔玛没给要几件，分不清买没买够，还留在“要买”",
    bought("QT", "1", 9) == "buy" and one(web, 1, AT, (ql,)) is None,
)
one(worker, 1, "update orders.order_lines set qty=0 where id=%s", (ql,))
check(
    "要几件写着 0、也一件没买的，不会算成买够了",
    bought("QT", "1", 0) == "buy" and one(web, 1, AT, (ql,)) is None,
)
one(worker, 1, "update orders.order_lines set qty=3 where id=%s", (ql,))
bought("QT", "1", 3)
one(worker, 1, "update orders.order_lines set status='shipped' where order_id=%s", (q,))
one(web, 1, "select orders.recalc_orders(array[%s]::bigint[])", (q,))
check(
    "沃尔玛显示发货了，到“在路上”",
    one(web, 1, "select stage from orders.orders where id=%s", (q,)) == "moving",
)
order("Q22", (1000, "pass", "acknowledged"))
check(
    "登记了采购以后又改成不买：从“等单号”到“要取消”，不会没人去取消",
    bought("Q22", "1") == "placed"
    and change("Q22", "1", "decision='rejected'") == "cancel"
    and counts("Q22") == {"cancel": 1},
    counts("Q22"),
)
half = order("Q18", (1000, "pass", "created"), (500, "pass", "created"))
check(
    "两行只买了一行，整单还在“要买”",
    half[1] == "buy" and bought("Q18", "1") == "buy" and counts("Q18") == {"buy": 1, "placed": 1},
)
two = [line("Q18", "1"), line("Q18", "2")]
check(
    "一次登记几行，也算得对",
    one(web, 1, BUY, (two, [0, 1])) == 2 and counts("Q18") == {"buy": 1, "placed": 1},
)
fails("别的团队的订单行，登记不了", web, 2, BUY, ([two[0]], [1]), want="找不到")
fails("同一行写两遍，不知道听哪个，被拒", web, 1, BUY, ([two[0]] * 2, [1, 2]), want="写了两遍")
fails("行和件数个数对不上，被拒", web, 1, BUY, (two, [1]), want="个数不一样")
for n in (None, -1):
    fails(f"买了几件写成 {n}，被拒", web, 1, BUY, ([two[0]], [n]), want="没写")
order("Q23", (1000, None, "created"), days=2)
order("Q24", (1000, None, "created"), days=4)
check(
    "从没审过的，下单 2 天的算在审，4 天的不算：机审只审最近 3 天",
    (counts("Q23"), counts("Q24")) == ({"waiting": 1}, {}),
    (counts("Q23"), counts("Q24")),
)
check(
    "老单本来就发货了的，照样写明在路上还是了结，不会空着",
    order("Q19", (1000, None, "shipped"), days=40)[1] == "moving"
    and order("Q20", (1000, None, "delivered"), days=40)[1] == "closed",
)

# ===== 标签怎么查 =====
#: 关了“机审拿不准的由用户看”的店，由查的人从店铺规则里取来
DECIDE = "select po from orders.orders where team_id=1 and n_decide > 0 and (shop_id <> all(%s::bigint[]) or n_decide > n_unsure) and po like 'T%%' order by po"
UNSEEN = "select po from orders.orders where team_id=1 and n_decide > 0 and n_decide = n_unsure and shop_id = any(%s::bigint[]) and po like 'T%%' order by po"
order("T1", (1000, "unsure", "created"))
order("T2", (1000, "reject", "created"))
order("T3", (1000, "unsure", "created"), (500, "reject", "created"))
order("T4", (1000, "pass", "created"))
check(
    "店开着“机审拿不准的由用户看”：拿不准的、机器说不买的，都在“要你定”",
    [r[0] for r in rows(web, 1, DECIDE, ([3],))] == ["T1", "T2", "T3"]
    and rows(web, 1, UNSEEN, ([3],)) == [],
)
check(
    "店关了它：只有拿不准的不出现，机器说不买的照样要人定；不出现的正好是店铺页数的那几单，一单不多一单不少",
    [r[0] for r in rows(web, 1, DECIDE, ([1],))] == ["T2", "T3"]
    and [r[0] for r in rows(web, 1, UNSEEN, ([1],))] == ["T1"],
)
CANCEL = """select po from orders.orders o where o.team_id=1 and o.n_cancel > 0 and po like 'T%%'
 and exists (select from orders.order_lines l where l.team_id=1 and l.order_id=o.id and l.decision='rejected' and l.status in ('new','created','acknowledged')
             and (l.cancel_asked_at is null or l.cancel_asked_at < now() - interval '1 hour'))"""
change("T2", "1", "decision='rejected'")
before = rows(web, 1, CANCEL)
change("T2", "1", "cancel_asked_at=now()")
hidden = rows(web, 1, CANCEL)
change("T2", "1", "cancel_asked_at=now()-interval '61 minutes'")
check(
    "点了“我去取消了”，先藏 1 小时；到点沃尔玛还没取消，再出来",
    (before, hidden, rows(web, 1, CANCEL)) == ([("T2",)], [], [("T2",)]),
    (before, hidden),
)
boss.execute(
    """insert into orders.orders (team_id, shop_id, po, ordered_at, status, n_decide, n_waiting, n_cancel, n_buy, n_placed)
       select 1, 1, 'BULK'||g, now()-g*interval '1 minute', case when g % 50 = 6 then 'shipped' else 'delivered' end, (g%50=1)::int, (g%50=2)::int, (g%50=3)::int, (g%50=4)::int, (g%50=5)::int from generate_series(1,20000) g"""
)
boss.execute("analyze orders.orders")
wrong = {}
for tab, where in (
    ("decide", "n_decide > 0 and (shop_id <> all('{3}'::bigint[]) or n_decide > n_unsure)"),
    ("waiting", "n_waiting > 0"),
    ("cancel", "n_cancel > 0"),
    ("buy", "n_buy > 0"),
    ("placed", "n_placed > 0"),
    ("moving", "status = 'shipped'"),
    ("list", "sort_at > now() - interval '30 days'"),
):
    page = f"explain select id from orders.orders where team_id=1 and {where} order by sort_at desc, id desc limit 50"
    plan = "\n".join(r[0] for r in rows(web, 1, page))
    if f"orders_{tab}" not in plan or "Seq Scan" in plan:
        wrong[tab] = plan
check("每个标签都走自己那个小索引，不翻整张表", wrong == {}, wrong)

# ===== 几个人同时改 =====
for i in (1, 2):
    one(
        worker,
        1,
        "insert into orders.order_lines(team_id,order_id,line_no,sku,goods_cents,verdict) values (1,%s,%s,'s',1000,'waiting')",
        (o, str(i)),
    )
one(web, 1, "select orders.recalc_orders(array[%s]::bigint[])", (o,))
check(
    "两行都在等资料，整单是“在审”",
    one(web, 1, "select stage from orders.orders where id=%s", (o,)) == "waiting",
)


def job(c, sql, wait):
    with Tx(c, 1) as k:
        k.execute("select orders.lock_orders(array[%s]::bigint[])", (o,))
        k.execute(sql)
        k.execute("select orders.recalc_orders(array[%s]::bigint[])", (o,))
        time.sleep(wait)


def first():
    job(
        conn("worker"),
        f"update orders.order_lines set verdict='unsure' where order_id={o} and line_no='1'",
        0.6,
    )


def second():
    time.sleep(0.2)
    job(
        conn("web"),
        f"update orders.order_lines set decision='approved' where order_id={o} and line_no='2'",
        0,
    )


together(first, second)
check(
    "机审和人同时改同一单的两行，结果没算错",
    one(web, 1, "select stage from orders.orders where id=%s", (o,)) == "decide",
    one(web, 1, "select stage from orders.orders where id=%s", (o,)),
)


def pull():
    with Tx(conn("worker"), 1) as k:
        k.execute(
            "insert into orders.orders(team_id,shop_id,po) values (1,1,'P1') on conflict do nothing"
        )
        k.execute("select orders.lock_orders(array[%s]::bigint[])", (o,))
        time.sleep(0.4)
        k.execute(
            "insert into orders.order_lines(team_id,order_id,line_no,sku,goods_cents) values (1,%s,'1','s',1200) on conflict (order_id,line_no) do update set goods_cents=excluded.goods_cents",
            (o,),
        )
        k.execute("select orders.recalc_orders(array[%s]::bigint[])", (o,))


def approve():
    time.sleep(0.1)
    with Tx(conn("web"), 1) as k:
        k.execute("select orders.lock_orders(array[%s]::bigint[])", (o,))
        k.execute(
            "update orders.order_lines set decision='approved' where order_id=%s and line_no='1'",
            (o,),
        )
        time.sleep(0.2)
        k.execute("select orders.recalc_orders(array[%s]::bigint[])", (o,))


def add(line):
    def f():
        with Tx(conn("worker"), 1) as k:
            k.execute(
                "insert into orders.order_lines(team_id,order_id,line_no,sku,goods_cents) values (1,%s,%s,'s',100)",
                (o, line),
            )
            time.sleep(0.3)
            k.execute("select orders.recalc_orders(array[%s]::bigint[])", (o,))

    return f


e = together(pull, approve)
check("拉订单和人批同一单同时来，都成功", e == [None, None], e)
e = together(add("8"), add("9"))
check(
    "两边同时给老订单加一行，都成功，金额对",
    e == [None, None]
    and one(web, 1, "select total_cents from orders.orders where id=%s", (o,)) == 2400,
    (e, one(web, 1, "select total_cents from orders.orders where id=%s", (o,))),
)
ob = one(
    worker, 1, "insert into orders.orders(team_id,shop_id,po) values (1,1,'BUSY') returning id"
)
lb = one(
    worker,
    1,
    "insert into orders.order_lines(team_id,order_id,line_no,sku,qty,goods_cents,verdict) values (1,%s,'1','s',1,100,'pass') returning id",
    (ob,),
)


def pull_busy():
    with Tx(conn("worker"), 1) as k:
        k.execute("select orders.lock_orders(array[%s]::bigint[])", (ob,))
        time.sleep(0.5)
        k.execute("update orders.order_lines set goods_cents=200 where id=%s", (lb,))
        k.execute("select orders.recalc_orders(array[%s]::bigint[])", (ob,))


def buy_busy():
    time.sleep(0.15)
    with Tx(conn("web"), 1) as k:
        k.execute(BUY, ([lb], [1]))


e = together(pull_busy, buy_busy)
check(
    "后台锁着单、正在改行的时候，网页登记采购：两边都成，采购登得上，不会互相等死",
    e == [None, None]
    and rows(web, 1, "select stage, total_cents from orders.orders where id=%s", (ob,))
    == [("placed", 200)],
    (e, rows(web, 1, "select stage, total_cents from orders.orders where id=%s", (ob,))),
)
fails(
    "平台没给行号，存不进去，要报出来",
    worker,
    1,
    "insert into orders.order_lines(team_id,order_id,line_no,sku) values (1,%s,'','s')",
    (o,),
    want="check",
)

# ===== 不许重复，团队之间不能串 =====
o2 = one(worker, 2, "insert into orders.orders(team_id,shop_id,po) values (2,2,'O2') returning id")
F = "violates foreign key"
for n, t, sql, w in (
    (
        "同一家店同一个 PO 存两单",
        1,
        "insert into orders.orders(team_id,shop_id,po) values (1,1,'P1')",
        "orders_shop_id_po_key",
    ),
    (
        "同一个订单行存两遍",
        1,
        f"insert into orders.order_lines(team_id,order_id,line_no,sku) values (1,{o},'1','s')",
        "order_lines_order_id_line_no_key",
    ),
    ("订单挂到别人的店", 2, "insert into orders.orders(team_id,shop_id,po) values (2,1,'X')", F),
    (
        "订单行挂到别人的订单",
        2,
        f"insert into orders.order_lines(team_id,order_id,line_no,sku) values (2,{o},'77','s')",
        F,
    ),
    (
        "指着没有的商品（订单行）",
        2,
        f"insert into orders.order_lines(team_id,order_id,line_no,sku,product_id) values (2,{o2},'1','s',99999999)",
        F,
    ),
):
    fails(n + "，被拒", worker, t, sql, want=w)
owner.execute(
    "create table orders.try_audits (team_id bigint not null, line_id bigint not null, foreign key (team_id, line_id) references orders.order_lines (team_id, id))"
)
ln = one(web, 1, "select min(id) from orders.order_lines")
owner.execute("insert into orders.try_audits values (1,%s)", (ln,))
fails(
    "机审结论、采购单指得到订单行，团队写错就指不到",
    owner,
    None,
    "insert into orders.try_audits values (2,%s)",
    (ln,),
    want="foreign key",
)
owner.execute("drop table orders.try_audits")
fails("订单永不删", worker, 1, "delete from orders.orders", want="permission denied")

# ===== 谁能写哪一列 =====
NO = "permission denied"
for who, c in (("网页", web), ("后台", worker)):
    for what, sql in (
        ("要买几行那个数", "orders.orders set n_buy=5"),
        ("整单的状态", "orders.orders set status='delivered'"),
        ("列表上那个词", "orders.orders set stage='closed'"),
        ("整单金额", "orders.orders set total_cents=1"),
        ("买够的时刻", "orders.order_lines set bought_at=now()"),
    ):
        fails(f"{who}直接改{what}，被拒", c, 1, f"update {sql} where team_id=1", want=NO)
for what, sql in (
    ("机器的结论", "verdict='pass'"),
    ("平台的状态", "status='delivered'"),
    ("金额", "goods_cents=1"),
    ("几件", "qty=1"),
):
    fails(
        f"网页改{what}，被拒",
        web,
        1,
        f"update orders.order_lines set {sql} where team_id=1",
        want=NO,
    )
fails(
    "网页自己造一张订单，被拒",
    web,
    1,
    "insert into orders.orders(team_id,shop_id,po) values (1,1,'WEB')",
    want=NO,
)
check(
    "货源网页填得了：不知道货源的单，人填上就能接着审",
    one(web, 1, "update orders.order_lines set product_id=3 where id=%s", (two[0],)) == 1,
)
LOCK, CALC = "select orders.lock_orders(%s::bigint[])", "select orders.recalc_orders(%s::bigint[])"
one(
    worker,
    2,
    "insert into orders.order_lines(team_id,order_id,line_no,sku) values (2,%s,'1','s')",
    (o2,),
)
pretend("update orders.orders set n_buy=9, status='new' where id=%s", (o2,))
with Tx(web, 1) as k:
    k.execute(LOCK, ([o2],))

    def touch():
        with Tx(conn("worker"), 2) as j:
            j.execute("set local lock_timeout='500ms'")
            j.execute("update orders.orders set customer_order_no='CO-2' where id=%s", (o2,))

    e = together(touch)
check("锁单也只锁自己团队的：甲拿乙的编号去锁，乙照样改得动", e == [None], e)
check(
    "算整单那一处用的是建表账号的身份，也只算自己团队的：甲拿乙的编号去算，一行都不动",
    one(web, 1, CALC, ([o2],)) == 0
    and one(web, 2, "select n_buy from orders.orders where id=%s", (o2,)) == 9,
)
check(
    "没说是哪个团队，也什么都不动",
    one(web, None, CALC, ([o2, o],)) == 0,
)
pretend("update orders.orders set n_buy=0 where id=%s", (o2,))

bad_values(
    "orders.orders.status=zzz;orders.order_lines.status=zzz;orders.order_lines.verdict=zzz;orders.order_lines.decision=zzz;orders.order_lines.qty=-1"
)
isolated("orders")
rights(
    "orders",
    """orders(team_id,shop_id,po,customer_order_no,ordered_at) worker insert
       orders(customer_order_no,ordered_at) worker update
       order_lines(decision,cancel_asked_at,product_id) team update
       order_lines(team_id,order_id,line_no,sku,product_id,title,qty,goods_cents,status,verdict) worker insert
       order_lines(sku,title,qty,goods_cents,status,verdict) worker update""",
)
done()
