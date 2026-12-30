"""模块 board：先放一放，和推过没有。待办本身不存，所以这里只有两张表。"""
# ruff: noqa: E501

from tests.schema.harness import (
    Tx,
    bad_values,
    check,
    done,
    fails,
    isolated,
    one,
    rights,
    rows,
    two_teams,
    web,
    worker,
)

two_teams()
SN = "insert into board.snoozes(team_id,todo,target,until,why,by_whom) values (1,'orders.decide',%s,now()+%s*interval '1 day',%s,'甲')"
one(web, 1, SN, ("12", 1, "等客户回话"))
fails("放一放不写为什么，被拒", web, 1, SN, ("13", 1, ""), want="check")
fails("一次放 8 天，被拒：最多 7 天", web, 1, SN, ("13", 8, "忙"), want="check")
fails("放到过去，被拒", web, 1, SN, ("13", -1, "忙"), want="check")
AGAIN = "update board.snoozes set until=now()+interval '2 days' where target='12'"
one(web, 1, AGAIN)
check(
    "再放一次，第几次由数据库数",
    one(web, 1, "select times from board.snoozes where target='12'") == 2,
)
fails("同一件放第三次，被拒", web, 1, AGAIN, want="check")
NO = "permission denied"
fails("放满两次以后，把次数改回 1，被拒", web, 1, "update board.snoozes set times=1", want=NO)
fails("放满两次以后，删了重加，被拒", web, 1, "delete from board.snoozes", want=NO)
fails(
    "放满两次以后，把这一行挪给另一件，好腾出位子，被拒",
    web,
    1,
    "update board.snoozes set target='99' where target='12'",
    want=NO,
)
fails(
    "把放的时间写成将来，好一次放一年，被拒",
    web,
    1,
    "insert into board.snoozes(team_id,todo,target,at,until,why,by_whom) values (1,'orders.decide','14',now()+interval '360 days',now()+interval '365 days','忙','甲')",
    want=NO,
)
BACK = "update board.snoozes set until=now() where target=%s"
one(web, 1, SN, ("15", 3, "忙"))
one(web, 1, BACK, ("15",))
check(
    "提前拿回来：马上到点，不算又放了一次",
    rows(web, 1, "select times, until<=now() from board.snoozes where target='15'") == [(1, True)],
)
one(web, 1, AGAIN.replace("'12'", "'15'"))
one(web, 1, BACK, ("15",))
fails(
    "放满两次、拿回来过的，再放还是被拒：拿回来不清零",
    web,
    1,
    AGAIN.replace("'12'", "'15'"),
    want="check",
)
one(worker, 1, "delete from board.snoozes where target='15'")
check(
    "那一件办完了，后台删掉这一行，下次再出现又能放两次",
    one(web, 1, SN, ("15", 1, "忙")) == 1,
)
NOTEAM = "insert into board.snoozes(team_id,todo,target,until,why,by_whom) values (null,'core.failed','disk',now()+interval '1 day','在等新硬盘','超级用户')"
fails("机器的待办没有团队，网页放不了", web, 1, NOTEAM, want="row-level security")
one(worker, None, NOTEAM)
fails("机器的待办，同一件也只有一行", worker, None, NOTEAM, want="duplicate key")
with Tx(web, all_=True) as k:
    seen = k.execute("select count(*) from board.snoozes where team_id is null").fetchone()[0]
check(
    "机器的待办放一放，团队看不到，超级用户看全部时看得到",
    one(web, 1, "select count(*) from board.snoozes where team_id is null") == 0 and seen == 1,
)

PU = "insert into board.pushes(team_id,todo,target,how) values (%s,%s,%s,'now') on conflict do nothing returning at"
one(worker, 1, PU, (1, "orders.decide", "12"))
with Tx(worker, 1) as k:
    twice = k.execute(PU, (1, "orders.decide", "12")).fetchone()
check("同一件推过了，再推一次什么都不写", twice is None)
one(worker, None, PU, (None, "collect.closed", "line1"))
with Tx(worker) as k:
    twice = k.execute(PU, (None, "collect.closed", "line1")).fetchone()
check("机器的提醒没有团队，也一样只推一次", twice is None)
check(
    "机器的提醒，团队看不到；后台看得到全部",
    rows(web, 1, "select todo from board.pushes") == [("orders.decide",)]
    and one(worker, None, "select count(*) from board.pushes") == 2,
)
fails("推没推过，网页写不了", web, 1, PU, (1, "x", "1"), want="permission denied")
one(worker, None, "delete from board.pushes where target='line1'")
check(
    "那一件没了就删掉记号，下次再出现照样会推",
    one(worker, None, PU, (None, "collect.closed", "line1")) is not None,
)

bad_values(
    "board.snoozes.todo=A B;board.snoozes.why=;board.snoozes.times=3;board.pushes.todo=;board.pushes.how=zzz"
)
isolated("board")
rights(
    "board",
    """snoozes(team_id,todo,target,until,why,by_whom) team insert
       snoozes(until,why,by_whom) team update
       snoozes worker delete
       pushes worker select insert delete""",
)
done()
