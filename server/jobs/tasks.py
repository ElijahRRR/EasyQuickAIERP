"""后台任务。这里只有“哪个任务调哪个函数、没成多久再来”，业务都在 modules 里。"""

import procrastinate

from server.core.queue import app
from server.core.runs import TryAgain
from server.modules.listings import operations as listings
from server.modules.orders import operations as orders
from server.modules.orders import review

#: 网络或平台一时不通，几秒后再试。只再试一次，还不行就等下一次定时
RETRY_IN = 300
_ONCE_MORE = procrastinate.RetryStrategy(max_attempts=1, wait=RETRY_IN, retry_exceptions=[TryAgain])


def _left(context: procrastinate.JobContext) -> int | None:
    """还有没有再试的机会。"""
    return RETRY_IN if context.job.attempts == 0 else None


@app.task(name="orders.pull_all", retry=_ONCE_MORE, pass_context=True)
def orders_pull_all(
    context: procrastinate.JobContext, team_id: int, shop_id: int, run_id: int
) -> None:
    orders.pull_all(team_id, shop_id, run_id, retry_in=_left(context))


@app.task(name="orders.check", retry=_ONCE_MORE, pass_context=True)
def orders_check(
    context: procrastinate.JobContext, team_id: int, shop_id: int, run_id: int
) -> None:
    orders.check(team_id, shop_id, run_id, retry_in=_left(context))


@app.task(name="orders.pull_changes")
def orders_pull_changes(team_id: int, shop_id: int) -> None:
    orders.pull_changes(team_id, shop_id)


@app.task(name="orders.review")
def orders_review(team_id: int) -> None:
    review.run(team_id)


@app.task(name="orders.review_all")
def orders_review_all(team_id: int) -> None:
    review.run(team_id, everything=True)


@app.task(name="listings.pull", retry=_ONCE_MORE, pass_context=True)
def listings_pull(
    context: procrastinate.JobContext, team_id: int, shop_id: int, run_id: int
) -> None:
    listings.pull(team_id, shop_id, run_id, retry_in=_left(context))
