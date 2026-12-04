"""Import of the Digitale Rentenübersicht (CSV export of rentenuebersicht.de)."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..auth.session import current_user
from ..db import get_db
from ..services import pension

router = APIRouter(prefix="/api", dependencies=[Depends(current_user)])


class ChoiceIn(BaseModel):
    line: int
    account_id: int | None = None  # None: create a new contract
    skip: bool = False
    name: str = Field(default="", max_length=120)


class OverviewIn(BaseModel):
    person_id: int
    text: str = Field(max_length=2 * 1024 * 1024)
    choices: list[ChoiceIn] | None = None


@router.post("/pensions/overview/preview")
def overview_preview(data: OverviewIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        return pension.preview(db, data.text, data.person_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.post("/pensions/overview/commit")
def overview_commit(data: OverviewIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    choices = {c.line: c.model_dump() for c in data.choices or []}
    try:
        return pension.commit(db, data.text, data.person_id, choices)
    except LookupError as exc:
        db.rollback()
        raise HTTPException(404, str(exc)) from None
    except ValueError as exc:
        db.rollback()
        raise HTTPException(422, str(exc)) from None
