from datetime import date
from decimal import Decimal
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, selectinload

from app.core.audit import audit
from app.core.deps import Scope, get_scope, require_roles
from app.core.money import ZERO, money
from app.database import get_db
from app.modules.foundation.models import FinancialPeriod
from app.modules.foundation.services import account_by_role, now
from app.modules.ledger import reports
from app.modules.ledger.models import JournalEntry, JournalLine
from app.modules.ledger.services import Line, approve_journal, build_journal, reverse_journal, serialize_journal

router = APIRouter(prefix="/api/ledger", tags=["Bookkeeping"])

PREPARERS = ("ACCOUNTS", "FINANCE_REVIEWER")


class LineIn(BaseModel):
    account_id: int
    debit: Decimal = Field(default=Decimal("0"), ge=0)
    credit: Decimal = Field(default=Decimal("0"), ge=0)
    party_type: Optional[Literal["CLIENT", "VENDOR"]] = None
    party_id: Optional[int] = None
    cost_centre: Optional[str] = None
    memo: Optional[str] = None


class JournalIn(BaseModel):
    entry_date: date
    narration: str = Field(min_length=3)
    voucher_type: Literal["Journal", "Contra"] = "Journal"
    idempotency_key: str = Field(min_length=3, max_length=120)
    lines: list[LineIn] = Field(min_length=2)


class OpeningLineIn(BaseModel):
    account_id: int
    debit: Decimal = Field(default=Decimal("0"), ge=0)
    credit: Decimal = Field(default=Decimal("0"), ge=0)
    party_type: Optional[Literal["CLIENT", "VENDOR"]] = None
    party_id: Optional[int] = None
    bill_reference: Optional[str] = None


class OpeningIn(BaseModel):
    as_of: date
    idempotency_key: str = Field(min_length=3, max_length=120)
    lines: list[OpeningLineIn] = Field(min_length=1)


class ReverseIn(BaseModel):
    reversal_date: date
    reason: str = Field(min_length=3)


class RejectIn(BaseModel):
    reason: str = Field(min_length=3)


def _get(db, scope, journal_id) -> JournalEntry:
    e = db.query(JournalEntry).options(selectinload(JournalEntry.lines).selectinload(JournalLine.account)).filter(
        JournalEntry.id == journal_id, JournalEntry.company_id == scope.company_id).first()
    if not e:
        raise HTTPException(status_code=404, detail="Journal not found")
    return e


def _party_name(db, scope, party_type, party_id):
    if not party_type:
        return None
    from app.modules.parties import party_ledger_name
    return party_ledger_name(db, scope, party_type, party_id)


@router.post("/journals", status_code=201)
def create_journal(data: JournalIn, scope: Scope = Depends(require_roles(*PREPARERS)), db: Session = Depends(get_db)):
    lines = [Line(account_id=l.account_id, debit=l.debit, credit=l.credit, party_type=l.party_type,
                  party_id=l.party_id, party_ledger_name=_party_name(db, scope, l.party_type, l.party_id),
                  bill_type="ON_ACCOUNT" if l.party_type else None, cost_centre=l.cost_centre, memo=l.memo)
             for l in data.lines]
    e = build_journal(db, scope, entry_date=data.entry_date, lines=lines, voucher_type=data.voucher_type,
                      source_type="MANUAL", idempotency_key=f"MANUAL:{data.idempotency_key}",
                      narration=data.narration, status="PENDING_APPROVAL")
    db.commit()
    return serialize_journal(_get(db, scope, e.id))


@router.post("/opening-balances", status_code=201)
def opening_balances(data: OpeningIn, scope: Scope = Depends(require_roles(*PREPARERS)), db: Session = Depends(get_db)):
    """ACC-005: imports opening balances; the difference goes to Opening Balance Equity."""
    equity = account_by_role(db, scope, "OPENING_BALANCE_EQUITY")
    lines, net = [], ZERO
    for l in data.lines:
        if l.debit and l.credit:
            raise HTTPException(status_code=422, detail="Opening line cannot have both debit and credit")
        net += money(l.debit) - money(l.credit)
        lines.append(Line(account_id=l.account_id, debit=l.debit, credit=l.credit, party_type=l.party_type,
                          party_id=l.party_id, party_ledger_name=_party_name(db, scope, l.party_type, l.party_id),
                          bill_reference=l.bill_reference, bill_type="NEW" if l.bill_reference else None,
                          memo="Opening balance"))
    if net:
        lines.append(Line(account_id=equity.id, debit=-net if net < 0 else ZERO, credit=net if net > 0 else ZERO,
                          memo="Opening balance difference"))
    e = build_journal(db, scope, entry_date=data.as_of, lines=lines, voucher_type="Journal", source_type="OPENING",
                      idempotency_key=f"OPENING:{data.idempotency_key}", narration=f"Opening balances as of {data.as_of}")
    db.commit()
    return serialize_journal(_get(db, scope, e.id))


@router.get("/journals")
def list_journals(status: Optional[str] = None, source_type: Optional[str] = None,
                  date_from: Optional[date] = None, date_to: Optional[date] = None, limit: int = 200,
                  scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    q = db.query(JournalEntry).options(selectinload(JournalEntry.lines).selectinload(JournalLine.account)).filter(
        JournalEntry.company_id == scope.company_id)
    if status:
        q = q.filter(JournalEntry.status == status)
    if source_type:
        q = q.filter(JournalEntry.source_type == source_type)
    if date_from:
        q = q.filter(JournalEntry.entry_date >= date_from)
    if date_to:
        q = q.filter(JournalEntry.entry_date <= date_to)
    return [serialize_journal(e) for e in q.order_by(JournalEntry.entry_date.desc(), JournalEntry.id.desc()).limit(min(limit, 1000))]


@router.get("/journals/{journal_id}")
def get_journal(journal_id: int, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    return serialize_journal(_get(db, scope, journal_id))


@router.post("/journals/{journal_id}/approve")
def approve(journal_id: int, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    e = db.query(JournalEntry).filter(JournalEntry.id == journal_id, JournalEntry.company_id == scope.company_id).with_for_update().first()
    if not e:
        raise HTTPException(status_code=404, detail="Journal not found")
    approve_journal(db, scope, e)
    db.commit()
    return serialize_journal(_get(db, scope, journal_id))


@router.post("/journals/{journal_id}/reject")
def reject(journal_id: int, data: RejectIn, scope: Scope = Depends(require_roles("APPROVER", "FINANCE_REVIEWER")), db: Session = Depends(get_db)):
    e = db.query(JournalEntry).filter(JournalEntry.id == journal_id, JournalEntry.company_id == scope.company_id).with_for_update().first()
    if not e:
        raise HTTPException(status_code=404, detail="Journal not found")
    if e.status != "PENDING_APPROVAL":
        raise HTTPException(status_code=409, detail=f"Journal is {e.status}")
    e.status, e.rejected_reason = "REJECTED", data.reason
    audit(db, scope, "JOURNAL_REJECTED", "journal", e.id, {"reason": data.reason})
    db.commit()
    return {"id": e.id, "status": e.status}


@router.post("/journals/{journal_id}/reverse")
def reverse(journal_id: int, data: ReverseIn, scope: Scope = Depends(require_roles("APPROVER", "FINANCE_REVIEWER")), db: Session = Depends(get_db)):
    e = db.query(JournalEntry).filter(JournalEntry.id == journal_id, JournalEntry.company_id == scope.company_id).with_for_update().first()
    if not e:
        raise HTTPException(status_code=404, detail="Journal not found")
    if e.source_type in {"TAX_INVOICE", "RECEIPT", "CREDIT_NOTE"}:
        raise HTTPException(status_code=409, detail="Correct this through the source document (credit note / receipt reversal), not a raw journal reversal")
    rev = reverse_journal(db, scope, e, data.reversal_date, data.reason)
    db.commit()
    return serialize_journal(_get(db, scope, rev.id))


# ---------------- Reports ----------------

def _fy_bounds(db, scope, d: date):
    p = db.query(FinancialPeriod).filter(FinancialPeriod.company_id == scope.company_id,
                                         FinancialPeriod.start_date <= d, FinancialPeriod.end_date >= d).first()
    return (p.start_date, p.end_date) if p else (date(d.year if d.month >= 4 else d.year - 1, 4, 1), d)


@router.get("/reports/trial-balance")
def trial_balance(as_of: Optional[date] = None, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    return reports.trial_balance(db, scope.company_id, as_of or date.today())


@router.get("/reports/profit-loss")
def profit_loss(date_from: Optional[date] = None, date_to: Optional[date] = None, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    end = date_to or date.today()
    start = date_from or _fy_bounds(db, scope, end)[0]
    return reports.profit_and_loss(db, scope.company_id, start, end)


@router.get("/reports/balance-sheet")
def balance_sheet(as_of: Optional[date] = None, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    end = as_of or date.today()
    return reports.balance_sheet(db, scope.company_id, end, _fy_bounds(db, scope, end)[0])


@router.get("/reports/ledger/{account_id}")
def ledger(account_id: int, date_from: Optional[date] = None, date_to: Optional[date] = None,
           party_type: Optional[str] = None, party_id: Optional[int] = None,
           scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    end = date_to or date.today()
    start = date_from or _fy_bounds(db, scope, end)[0]
    return reports.account_ledger(db, scope.company_id, account_id, start, end, party_type, party_id)


@router.get("/reports/day-book")
def day_book(date_from: Optional[date] = None, date_to: Optional[date] = None, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    end = date_to or date.today()
    return reports.day_book(db, scope.company_id, date_from or end, end)
