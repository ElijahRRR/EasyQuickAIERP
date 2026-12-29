from typing import Annotated

from fastapi import APIRouter, Cookie, Response
from pydantic import Field

from server.api.deps import COOKIE, Me
from server.core import auth
from server.core.schema import Model
from server.core.settings import get_settings
from server.modules.teams import service as teams

router = APIRouter(prefix="/api", tags=["登录"])


class SignIn(Model):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200, repr=False)


class Team(Model):
    id: int
    name: str


class Whoami(Model):
    name: str
    superuser: bool
    team_id: int | None
    role: str | None
    #: 能看到的团队。超级用户是全部，成员只有自己的
    teams: list[Team]


@router.post("/sign-in", status_code=204)
def sign_in(form: SignIn, response: Response) -> None:
    s = get_settings()
    response.set_cookie(
        COOKIE,
        auth.sign_in(form.email, form.password),
        max_age=s.session_days * 86400,
        httponly=True,
        secure=s.cookie_secure,
        samesite="lax",
    )


@router.post("/sign-out", status_code=204)
def sign_out(
    response: Response, session: Annotated[str | None, Cookie(alias=COOKIE)] = None
) -> None:
    if session:
        auth.sign_out(session)
    response.delete_cookie(COOKIE)


@router.get("/me")
def me(actor: Me) -> Whoami:
    return Whoami(
        name=actor.name,
        superuser=actor.superuser,
        team_id=actor.team_id,
        role=actor.role,
        teams=[Team(**t) for t in teams.visible(actor)],
    )
