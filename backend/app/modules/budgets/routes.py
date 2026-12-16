import re
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, selectinload

from app.core.audit import audit, raise_exception
from app.core.deps import Scope, get_scope, require_roles
from app.core.money import ZERO, money
from app.database import get_db
from app.modules.budgets.models import Budget, BudgetLine
from app.modules.foundation.models import Account
from app.modules.foundation.services import now
from app.modules.ledger.reports import _balances

router = APIRouter(prefix="/api/budgets", tags=["Budgets"])
WARN_AT = Decimal("0.90")


def fy_months(fy: str) -> list[date]:
    if not re.fullmatch(r"\d{4}-\d{2}", fy) or int(fy[5:]) != (int(fy[:4]) + 1) % 100:
        raise HTTPException(status_code=422, detail="Financial year must look like 2026-27")
    y = int(fy[:4])
    return [date(y, m, 1) for m in range(4, 13)] + [date(y + 1, m, 1) for m in (1, 2, 3)]


def month_end(d: date) -> date:
    return date(d.year + (d.month == 12), d.month % 12 + 1, 1) - timedelta(days=1)


class LineIn(BaseModel):
    account_id: int
    annual_amount: Optional[Decimal] = Field(default=None, ge=0)     # spread evenly over 12 months
    months: Optional[dict[str, Decimal]] = None                       # or explicit {"2026-04": 1000, ...}


class BudgetIn(BaseModel):
    fy_code: str
    name: str = Field(min_length=2, max_length=200)
    notes: Optional[str] = None
    lines: list[LineIn] = Field(min_length=1)


def _get(db, scope, bid, lock=False) -> Budget:
    q = db.query(Budget).options(selectinload(Budget.lines)).filter(Budget.id == bid, Budget.company_id == scope.company_id)
    if lock:
        q = q.with_for_update()
    b = q.first()
    if not b:
        raise HTTPException(status_code=404, detail="Budget not found")
    return b


def ser(b: Budget) -> dict:
    total = sum((money(l.amount) for l in b.lines), ZERO)
    return {"id": b.id, "fy_code": b.fy_code, "name": b.name, "status": b.status, "notes": b.notes, "created_by": b.created_by,
            "approved_by": b.approved_by, "approved_at": b.approved_at, "accounts": len({l.account_id for l in b.lines}), "total": total}


@router.post("", status_code=201)
def create(data: BudgetIn, scope: Scope = Depends(require_roles("ACCOUNTS", "FINANCE_REVIEWER")), db: Session = Depends(get_db)):
    months = fy_months(data.fy_code)
    valid = {m.strftime("%Y-%m"): m for m in months}
    b = Budget(tenant_id=scope.tenant_id, company_id=scope.company_id, fy_code=data.fy_code, name=data.name, notes=data.notes, created_by=scope.actor)
    seen = set()
    for ln in data.lines:
        acc = db.query(Account).filter(Account.id == ln.account_id, Account.company_id == scope.company_id).first()
        if not acc or acc.account_type not in ("EXPENSE", "INCOME"):
            raise HTTPException(status_code=422, detail=f"Account {ln.account_id} must be an income or expense account of this company")
        if ln.account_id in seen:
            raise HTTPException(status_code=422, detail=f"Account {acc.code} appears twice")
        seen.add(ln.account_id)
        if (ln.annual_amount is None) == (ln.months is None):
            raise HTTPException(status_code=422, detail=f"Account {acc.code}: give either annual_amount or months")
        if ln.annual_amount is not None:
            each = (ln.annual_amount / 12).quantize(Decimal("0.01"))
            amounts = {m: each for m in months}
            amounts[months[-1]] = money(ln.annual_amount) - each * 11          # last month absorbs rounding
        else:
            bad = [k for k in ln.months if k not in valid]
            if bad:
                raise HTTPException(status_code=422, detail=f"Months outside {data.fy_code}: {', '.join(bad)}")
            amounts = {valid[k]: v for k, v in ln.months.items()}
        for m, amt in amounts.items():
            b.lines.append(BudgetLine(account_id=ln.account_id, month_start=m, amount=money(amt)))
    db.add(b)
    db.flush()
    audit(db, scope, "BUDGET_CREATED", "budget", b.id, {"fy": b.fy_code})
    db.commit()
    return ser(b)


@router.get("")
def list_budgets(scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    return [ser(b) for b in db.query(Budget).options(selectinload(Budget.lines)).filter(Budget.company_id == scope.company_id).order_by(Budget.id.desc())]


@router.post("/{bid}/approve")
def approve(bid: int, scope: Scope = Depends(require_roles("APPROVER", "FINANCE_REVIEWER")), db: Session = Depends(get_db)):
    b = _get(db, scope, bid, lock=True)
    if b.status != "DRAFT":
        raise HTTPException(status_code=409, detail=f"Budget is {b.status}")
    if b.created_by == scope.actor:
        raise HTTPException(status_code=403, detail="Maker-checker: you cannot approve a budget you created")
    for old in db.query(Budget).filter(Budget.company_id == scope.company_id, Budget.fy_code == b.fy_code, Budget.status == "APPROVED"):
        old.status = "SUPERSEDED"
    b.status, b.approved_by, b.approved_at = "APPROVED", scope.actor, now()
    audit(db, scope, "BUDGET_APPROVED", "budget", b.id)
    db.commit()
    return ser(b)


def vs_actual(db: Session, scope: Scope, b: Budget, month: date) -> dict:
    months = fy_months(b.fy_code)
    first = month.replace(day=1)
    if first not in months:
        raise HTTPException(status_code=422, detail=f"{first:%Y-%m} is not in {b.fy_code}")
    start = months[0]
    accounts = {a.id: a for a in db.query(Account).filter(Account.company_id == scope.company_id,
                                                          Account.id.in_({l.account_id for l in b.lines}))}
    cur = _balances(db, scope.company_id, first, month_end(first))
    ytd = _balances(db, scope.company_id, start, month_end(first))
    rows = []
    for aid, acc in sorted(accounts.items(), key=lambda kv: kv[1].code):
        lines = [l for l in b.lines if l.account_id == aid]
        b_month = sum((money(l.amount) for l in lines if l.month_start == first), ZERO)
        b_ytd = sum((money(l.amount) for l in lines if l.month_start <= first), ZERO)
        b_year = sum((money(l.amount) for l in lines), ZERO)

        def actual(sums):
            d, c = sums.get(aid, (ZERO, ZERO))
            return (d - c) if acc.account_type == "EXPENSE" else (c - d)
        a_month, a_ytd = actual(cur), actual(ytd)
        used = (a_ytd / b_ytd) if b_ytd else None
        if acc.account_type == "EXPENSE":
            flag = "OVER" if a_ytd > b_ytd else "WARNING" if used is not None and used >= WARN_AT else "OK"
        else:
            flag = "BELOW_TARGET" if b_ytd and a_ytd < b_ytd * WARN_AT else "OK"
        rows.append({"account_id": aid, "code": acc.code, "name": acc.name, "type": acc.account_type,
                     "budget_month": b_month, "actual_month": a_month, "budget_ytd": b_ytd, "actual_ytd": a_ytd,
                     "variance_ytd": (b_ytd - a_ytd) if acc.account_type == "EXPENSE" else (a_ytd - b_ytd),
                     "budget_year": b_year, "used_pct": (used * 100).quantize(Decimal("0.1")) if used is not None else None, "flag": flag})
    return {"budget": ser(b), "month": first, "rows": rows}


@router.get("/{bid}/vs-actual")
def get_vs_actual(bid: int, month: date, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    return vs_actual(db, scope, _get(db, scope, bid), month)


@router.post("/{bid}/check")
def check(bid: int, month: date, scope: Scope = Depends(require_roles("ACCOUNTS", "FINANCE_REVIEWER")), db: Session = Depends(get_db)):
    """Raises a finance exception for every expense line that is over its year-to-date budget."""
    b = _get(db, scope, bid)
    if b.status != "APPROVED":
        raise HTTPException(status_code=409, detail="Only an APPROVED budget is monitored")
    res = vs_actual(db, scope, b, month)
    raised = 0
    for r in res["rows"]:
        if r["flag"] == "OVER":
            raise_exception(db, scope.tenant_id, scope.company_id, f"BUDGET_OVER_{b.id}_{r['code']}_{res['month']:%Y%m}",
                            f"{r['code']} {r['name']}: spent {r['actual_ytd']} against a year-to-date budget of {r['budget_ytd']} ({res['month']:%b %Y}).",
                            severity="MEDIUM", owner_role="APPROVER", entity_type="budget", entity_id=b.id)
            raised += 1
    db.commit()
    return {"month": res["month"], "over_budget_lines": raised}
