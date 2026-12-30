"""谁能做什么。权限只在后台判断，页面上藏按钮只是好看。"""

from server.core.actor import Actor
from server.core.db import Scope, all_teams, team
from server.core.errors import NotAllowed

#: 团队管理员才能做的。没写在这里的，成员也能做
ADMIN_ONLY = {
    "shops.create": "登记店铺",
    "shops.edit": "改店铺",
    "shops.enable": "启用店铺",
    "shops.pause": "停用店铺",
    "shops.resume": "重新启用店铺",
    "shops.link": "换店铺凭证或代理",
    "shops.plan": "改店铺的经营规则",
    "rules.haul": "改搬砖规则",
    "rules.order": "改审单设置",
}


def require(actor: Actor, action: str, team_id: int) -> None:
    """不能做就抛出 NotAllowed。系统自己做的动作不在这里拦，由业务规则管。"""
    if actor.kind == "system" or actor.superuser:
        return
    if actor.team_id != team_id:
        # 成员碰不到别的团队：正常情况下查询那一步就已经“没找到”了，这里是第二道
        raise NotAllowed("这不是你团队的数据")
    if action in ADMIN_ONLY and actor.role != "admin":
        raise NotAllowed(f"只有团队管理员能{ADMIN_ONLY[action]}")


def read_scope(actor: Actor, team_id: int | None = None) -> Scope:
    """看数据用的范围。超级用户不选团队就是全部；成员永远是自己的团队，选别的也没用。"""
    if actor.superuser:
        return team(team_id) if team_id is not None else all_teams()
    if actor.team_id is None:
        raise NotAllowed("这个账号还没有加入团队")
    return team(actor.team_id)
