"""登录。密码用 Argon2 存；登录后给浏览器一个随机令牌，数据库里只存它的哈希。"""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from pwdlib import PasswordHash

from server.core import db
from server.core.actor import Actor
from server.core.errors import NotSignedIn, UserError
from server.core.settings import get_settings

MAX_FAILS = 5
LOCK_MINUTES = 15
MIN_PASSWORD = 10

_hasher = PasswordHash.recommended()
#: 账号不存在时也照样算一次哈希，让两种情况花的时间一样，猜不出邮箱有没有注册
_DUMMY = _hasher.hash("no-such-account")
_WRONG = "邮箱或密码不对"


def hash_password(password: str) -> str:
    if len(password) < MIN_PASSWORD:
        raise UserError("weak_password", f"密码至少 {MIN_PASSWORD} 位", field="password")
    return _hasher.hash(password)


def _digest(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def sign_in(email: str, password: str) -> str:
    """返回会话令牌。"""
    now = datetime.now(UTC)
    problem: UserError | None = None
    token = secrets.token_urlsafe(32)
    # 失败次数要留下来，所以先提交这个事务，再报错
    with db.tx(db.Scope(auth=True)) as conn:
        user = conn.execute(
            "select id, password_hash, active, failed_logins, locked_until"
            " from users where email = %s for update",
            (email.strip().lower(),),
        ).fetchone()
        if user is None:
            _hasher.verify(password, _DUMMY)
            problem = NotSignedIn(_WRONG)
        elif user["locked_until"] and user["locked_until"] > now:
            minutes = int((user["locked_until"] - now).total_seconds() // 60) + 1
            problem = NotSignedIn(f"输错太多次，{minutes} 分钟后再试")
        else:
            ok, new_hash = _hasher.verify_and_update(password, user["password_hash"])
            if not ok:
                fails = user["failed_logins"] + 1
                locked = now + timedelta(minutes=LOCK_MINUTES) if fails >= MAX_FAILS else None
                conn.execute(
                    "update users set failed_logins = %s, locked_until = %s where id = %s",
                    (0 if locked else fails, locked, user["id"]),
                )
                problem = NotSignedIn(_WRONG)
            elif not user["active"]:
                problem = NotSignedIn("这个账号已经停用")
            else:
                conn.execute(
                    "update users set failed_logins = 0, locked_until = null, last_login_at = %s,"
                    " password_hash = coalesce(%s, password_hash) where id = %s",
                    (now, new_hash, user["id"]),
                )
                conn.execute("delete from sessions where expires_at < %s", (now,))
                conn.execute(
                    "insert into sessions (token_hash, user_id, expires_at) values (%s, %s, %s)",
                    (
                        _digest(token),
                        user["id"],
                        now + timedelta(days=get_settings().session_days),
                    ),
                )
    if problem:
        raise problem
    return token


def sign_out(token: str) -> None:
    with db.tx(db.Scope(auth=True)) as conn:
        conn.execute("delete from sessions where token_hash = %s", (_digest(token),))


def who(token: str | None) -> Actor:
    if not token:
        raise NotSignedIn
    with db.tx(db.Scope(auth=True)) as conn:
        user = conn.execute(
            "select u.id, u.name, u.is_superuser, u.team_id, u.role"
            " from sessions s join users u on u.id = s.user_id"
            " where s.token_hash = %s and s.expires_at > now() and u.active",
            (_digest(token),),
        ).fetchone()
    if user is None:
        raise NotSignedIn("登录过期了，请重新登录")
    return Actor(
        kind="user",
        user_id=user["id"],
        name=user["name"],
        superuser=user["is_superuser"],
        team_id=user["team_id"],
        role=user["role"],
    )
