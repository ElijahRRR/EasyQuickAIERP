from datetime import datetime

from fastapi import APIRouter, Query
from pydantic import Field

from server.api.deps import Me
from server.core.schema import Model
from server.modules.rules import operations, service
from server.modules.rules.rules import HaulRule
from server.modules.teams import service as teams

router = APIRouter(prefix="/api", tags=["搬砖规则"])


class Rule(Model):
    id: int
    team_id: int
    name: str
    body: HaulRule
    version: int
    updated_at: datetime
    shops: int


class NewRule(Model):
    team_id: int | None = None
    name: str = Field(min_length=1, max_length=60)
    body: HaulRule


class SaveRule(Model):
    name: str = Field(min_length=1, max_length=60)
    body: HaulRule
    #: 打开页面时看到的版本
    version: int


class Created(Model):
    id: int


@router.get("/haul-rules")
def list_rules(actor: Me, team_id: int | None = Query(None, alias="teamId")) -> list[Rule]:
    return [Rule(**r) for r in service.listing(actor, team_id)]


@router.post("/haul-rules", status_code=201)
def create_rule(form: NewRule, actor: Me) -> Created:
    team_id = teams.target(actor, form.team_id)
    return Created(id=operations.create(actor, team_id, form.name, form.body))


@router.put("/haul-rules/{rule_id}", status_code=204)
def save_rule(rule_id: int, form: SaveRule, actor: Me) -> None:
    operations.save(actor, rule_id, form.name, form.body, form.version)
