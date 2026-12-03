"""Taxes: allowance orders (Freistellungsaufträge), capital income per bank, advance lump sum, export."""

from datetime import date
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..auth.session import current_user
from ..db import get_db
from ..services import tax

router = APIRouter(prefix="/api", dependencies=[Depends(current_user)])


class SettingsIn(BaseModel):
    joint_person_ids: list[int] = Field(default_factory=list, max_length=2)
    church: dict[str, str] = Field(default_factory=dict)
    base_rates: dict[str, str] = Field(default_factory=dict)


class OrderIn(BaseModel):
    institution: str = Field(min_length=1, max_length=120)
    amount: Decimal = Field(ge=0, le=100000)
    note: str = Field(default="", max_length=500)


class OrdersIn(BaseModel):
    year: int = Field(ge=2009, le=2100)
    unit: str = Field(min_length=1, max_length=20)
    orders: list[OrderIn] = Field(default_factory=list, max_length=50)


class FundTypeIn(BaseModel):
    fund_type: str | None = None


def _year(year: int | None) -> int:
    today = date.today()
    year = year or today.year
    if not (2009 <= year <= today.year + 1):
        raise HTTPException(422, "Ungültiges Jahr")
    return year


@router.get("/tax")
def get_tax(year: int | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    return tax.overview(db, _year(year))


@router.get("/tax/settings")
def get_settings(db: Session = Depends(get_db)) -> dict[str, Any]:
    return tax.get_settings(db)


@router.put("/tax/settings")
def put_settings(data: SettingsIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        return tax.save_settings(db, data.joint_person_ids, data.church, data.base_rates)
    except (ValueError, ArithmeticError) as exc:
        db.rollback()
        raise HTTPException(422, str(exc) if isinstance(exc, ValueError) and str(exc) else "Ungültige Angabe") from None


@router.put("/tax/orders")
def put_orders(data: OrdersIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        tax.set_orders(db, tax.get_settings(db), data.unit, data.year, [o.model_dump() for o in data.orders])
    except ValueError as exc:
        db.rollback()
        raise HTTPException(422, str(exc)) from None
    return tax.overview(db, _year(data.year))


@router.put("/tax/funds/{instrument_id}")
def put_fund_type(instrument_id: int, data: FundTypeIn, db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        inst = tax.set_fund_type(db, instrument_id, data.fund_type)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    ft = tax.fund_type(inst)
    return {"instrument_id": inst.id, "fund_type": ft, "guessed": "fund_type" not in (inst.details or {})}


@router.get("/tax/export.csv")
def export(year: int | None = None, db: Session = Depends(get_db)) -> Response:
    y = _year(year)
    body = "﻿" + tax.export_csv(db, y)  # BOM: Excel reads UTF-8
    return Response(
        body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="kapitalertraege-{y}.csv"', "Cache-Control": "no-store"},
    )
