"""时间表。全系统只有这一处按时间做事，其余都是上一件做完接着做下一件。

电脑睡着时错过的，醒来只补最近一次。
"""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from procrastinate.exceptions import ConnectorException
from procrastinate.jobs import Status

from server.core import db, queue
from server.core.actor import SYSTEM
from server.core.queue import app
from server.core.settings import get_settings
from server.modules.listings import operations as listings
from server.modules.orders import operations as orders
from server.modules.shops import service as shops

#: 每家店的在线商品多久核对一次。店和店错开，不挤在一起
LISTING_EVERY_HOURS = 6


def daily(clock: str) -> str:
    """'03:10' 变成定时用的写法。时间表按 UTC 算，这里换成你那边的钟点。"""
    hour, minute = map(int, clock.split(":"))
    here = datetime.now(ZoneInfo(get_settings().timezone))
    at = here.replace(hour=hour, minute=minute).astimezone(UTC)
    return f"{at.minute} {at.hour} * * *"


@app.periodic(cron="*/10 * * * *")
@app.task(name="schedule.order_changes", queue="normal", queueing_lock="schedule.order_changes")
def order_changes(timestamp: int) -> None:
    for team_id, shop_id in shops.active():
        with db.tx(db.team(team_id)) as conn:
            queue.enqueue(
                conn,
                "orders.pull_changes",
                lock=orders.lock_name(shop_id),
                team_id=team_id,
                shop_id=shop_id,
            )


@app.periodic(cron=daily("03:10"))
@app.task(name="schedule.order_check", queue="normal", queueing_lock="schedule.order_check")
def order_check(timestamp: int) -> None:
    for team_id, shop_id in shops.active():
        with db.tx(db.team(team_id)) as conn:
            shops.lock(conn, shop_id)
            orders.start_check(conn, team_id, shop_id)


@app.periodic(cron="25 * * * *")
@app.task(name="schedule.listings", queue="normal", queueing_lock="schedule.listings")
def listing_pulls(timestamp: int) -> None:
    """每小时轮到六分之一的店。"""
    turn = timestamp // 3600 % LISTING_EVERY_HOURS
    for team_id, shop_id in shops.active():
        if shop_id % LISTING_EVERY_HOURS == turn:
            with db.tx(db.team(team_id)) as conn:
                shops.lock(conn, shop_id)
                listings.start_pull(conn, SYSTEM, team_id, shop_id)


@app.periodic(cron="* * * * *")
@app.task(
    name="schedule.rescue", queue="urgent", queueing_lock="schedule.rescue", pass_context=True
)
async def rescue(context: object, timestamp: int) -> None:
    """程序被关掉、电脑重启时，做到一半的任务重新排队。重做一遍不会多出数据。"""
    for job in await app.job_manager.get_stalled_jobs(seconds_since_heartbeat=60):
        try:
            await app.job_manager.retry_job(job)
        except ConnectorException:
            # 同一件事已经又排了一次，这一个不用重做。不收掉的话它会一直占着这家店的锁
            await app.job_manager.finish_job(job, status=Status.FAILED, delete_job=True)
