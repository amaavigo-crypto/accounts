"""Payroll in the books. The HR payroll module (separate system) calculates and approves a run; it then sends the locked
month's totals here. The accounting side never recomputes salaries: it books what HR sends, once, and tracks what is still
owed to staff and to the PF / ESI / PT / TDS / LWF authorities.

  POST /api/payroll/journal            month totals -> one journal (pending approval by someone other than the sender)
  POST /api/payroll/salary-payment     net pay paid from the bank
  POST /api/payroll/statutory-payment  PF / ESI / PT / TDS / LWF paid to the authority
  GET  /api/payroll/summary            what is still payable
"""
from calendar import monthrange
from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.deps import Scope, get_scope, require_roles
from app.core.money import ZERO, money
from app.database import get_db
from app.modules.foundation.services import account_by_role, ensure_period_open, scoped_account
from app.modules.ledger.models import JournalEntry, JournalLine
from app.modules.ledger.services import Line, build_journal

router = APIRouter(prefix="/api/payroll", tags=["Payroll"])
ROLES = ("ACCOUNTS", "FINANCE_REVIEWER")

# head -> (system role of the payable account)
HEADS = {"PF": "PF_PAYABLE", "ESI": "ESI_PAYABLE", "PT": "PT_PAYABLE", "TDS": "SALARY_TDS_PAYABLE", "LWF": "LWF_PAYABLE"}


class CostSplit(BaseModel):
    cost_centre: str = Field(min_length=1, max_length=100)
    amount: Decimal = Field(gt=0)


class PayrollJournalIn(BaseModel):
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    source_reference: str = Field(min_length=3, max_length=100)     # the HR payroll run id / fingerprint: makes a resend harmless
    gross: Decimal = Field(ge=0)
    reimbursements: Decimal = Field(default=Decimal("0"), ge=0)
    employer_pf: Decimal = Field(default=Decimal("0"), ge=0)         # employer PF + EDLI + admin charges
    employer_esi: Decimal = Field(default=Decimal("0"), ge=0)
    employer_lwf: Decimal = Field(default=Decimal("0"), ge=0)
    net_pay: Decimal = Field(ge=0)
    pf_payable: Decimal = Field(default=Decimal("0"), ge=0)          # employee + employer share
    esi_payable: Decimal = Field(default=Decimal("0"), ge=0)
    pt: Decimal = Field(default=Decimal("0"), ge=0)
    tds: Decimal = Field(default=Decimal("0"), ge=0)
    lwf_payable: Decimal = Field(default=Decimal("0"), ge=0)
    other_recoveries: Decimal = Field(default=Decimal("0"), ge=0)    # loans, advances, other deductions
    cost_centres: list[CostSplit] = []                                # optional split of salary expense (gross + reimbursements)
    notes: Optional[str] = None


def _bal(db, scope, account_id: int, end: date) -> Decimal:
    v = db.query(func.coalesce(func.sum(JournalLine.credit - JournalLine.debit), 0)).join(JournalEntry).filter(
        JournalEntry.company_id == scope.company_id, JournalEntry.status == "APPROVED", JournalLine.account_id == account_id,
        JournalEntry.entry_date <= end).scalar()
    return money(v)


def _pending(db, scope, account_id: int) -> Decimal:
    """Credits on the account that are booked but not yet approved (shown separately; they are not payable yet)."""
    v = db.query(func.coalesce(func.sum(JournalLine.credit - JournalLine.debit), 0)).join(JournalEntry).filter(
        JournalEntry.company_id == scope.company_id, JournalEntry.status == "PENDING_APPROVAL", JournalLine.account_id == account_id).scalar()
    return money(v)


@router.post("/journal", status_code=201)
def payroll_journal(data: PayrollJournalIn, scope: Scope = Depends(require_roles(*ROLES)), db: Session = Depends(get_db)):
    y, m = int(data.month[:4]), int(data.month[5:])
    entry_date = date(y, m, monthrange(y, m)[1])
    expense_total = money(data.gross) + money(data.reimbursements)
    debits = expense_total + money(data.employer_pf) + money(data.employer_esi) + money(data.employer_lwf)
    credits = (money(data.net_pay) + money(data.pf_payable) + money(data.esi_payable) + money(data.pt)
               + money(data.tds) + money(data.lwf_payable) + money(data.other_recoveries))
    if debits != credits:
        raise HTTPException(status_code=422, detail=f"The payroll totals do not balance: expense side {debits}, liability side {credits} "
                                                    f"(difference {debits - credits}). Check the HR run before sending it.")
    if not debits:
        raise HTTPException(status_code=422, detail="The payroll run has no amounts to book")
    if data.cost_centres:
        if sum((money(c.amount) for c in data.cost_centres), ZERO) != expense_total:
            raise HTTPException(status_code=422, detail="Cost centre amounts must add up to gross pay plus reimbursements")
    lines: list[Line] = []
    sal = account_by_role(db, scope, "SALARY_EXPENSE").id
    if data.cost_centres:
        lines += [Line(account_id=sal, debit=money(c.amount), cost_centre=c.cost_centre, memo=f"Salaries {data.month}") for c in data.cost_centres]
    else:
        lines.append(Line(account_id=sal, debit=expense_total, memo=f"Salaries {data.month}"))
    for amount, role, memo in ((data.employer_pf, "EMPLOYER_PF_EXPENSE", "Employer PF, EDLI, admin"), (data.employer_esi, "EMPLOYER_ESI_EXPENSE", "Employer ESI"),
                               (data.employer_lwf, "EMPLOYER_LWF_EXPENSE", "Employer LWF")):
        if money(amount):
            lines.append(Line(account_id=account_by_role(db, scope, role).id, debit=money(amount), memo=memo))
    for amount, role, memo in ((data.net_pay, "SALARY_PAYABLE", "Net pay"), (data.pf_payable, "PF_PAYABLE", "PF (employee + employer)"),
                               (data.esi_payable, "ESI_PAYABLE", "ESI (employee + employer)"), (data.pt, "PT_PAYABLE", "Professional tax"),
                               (data.tds, "SALARY_TDS_PAYABLE", "TDS on salary"), (data.lwf_payable, "LWF_PAYABLE", "LWF"),
                               (data.other_recoveries, "EMPLOYEE_RECOVERIES", "Loans, advances, other recoveries")):
        if money(amount):
            lines.append(Line(account_id=account_by_role(db, scope, role).id, credit=money(amount), memo=memo))
    ensure_period_open(db, scope, entry_date)
    entry = build_journal(db, scope, entry_date=entry_date, lines=lines, voucher_type="Journal", source_type="PAYROLL",
                          source_reference=data.source_reference, idempotency_key=f"PAYROLL:{data.month}:{data.source_reference}",
                          narration=f"Payroll for {data.month} ({data.source_reference}) {data.notes or ''}".strip())
    audit(db, scope, "PAYROLL_JOURNAL_RECEIVED", "journal", entry.id, {"month": data.month, "reference": data.source_reference, "total": entry.total_amount})
    db.commit()
    return {"journal_id": entry.id, "status": entry.status, "total": entry.total_amount, "month": data.month}


class SalaryPaymentIn(BaseModel):
    payment_date: date
    amount: Decimal = Field(gt=0)
    bank_account_id: int
    reference: str = Field(min_length=3, max_length=100)           # bank batch / UTR
    month: Optional[str] = Field(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$")


def _bank(db, scope, account_id):
    bank = scoped_account(db, scope, account_id)
    if not bank.is_bank:
        raise HTTPException(status_code=422, detail="Not a bank account")
    return bank


@router.post("/salary-payment", status_code=201)
def salary_payment(data: SalaryPaymentIn, scope: Scope = Depends(require_roles(*ROLES)), db: Session = Depends(get_db)):
    """Net pay paid out of the bank. Capped at the approved salary payable, so staff cannot be paid more than was booked."""
    bank = _bank(db, scope, data.bank_account_id)
    payable = account_by_role(db, scope, "SALARY_PAYABLE")
    left = _bal(db, scope, payable.id, data.payment_date)
    if money(data.amount) > left:
        raise HTTPException(status_code=422, detail=f"Only {left} of salary is payable at this date (approved payroll journals less payments)")
    ensure_period_open(db, scope, data.payment_date)
    entry = build_journal(db, scope, entry_date=data.payment_date, voucher_type="Payment", source_type="PAYROLL_PAYMENT", source_reference=data.reference,
                          idempotency_key=f"PAYROLL_PAYMENT:{data.reference}", narration=f"Salary paid {data.month or ''} {data.reference}".strip(),
                          lines=[Line(account_id=payable.id, debit=money(data.amount), memo=data.month),
                                 Line(account_id=bank.id, credit=money(data.amount), memo=data.reference)])
    audit(db, scope, "PAYROLL_PAYMENT_POSTED", "journal", entry.id, {"amount": data.amount, "reference": data.reference})
    db.commit()
    return {"journal_id": entry.id, "status": entry.status}


class StatutoryPaymentIn(BaseModel):
    head: str = Field(pattern="^(PF|ESI|PT|TDS|LWF)$")
    payment_date: date
    amount: Decimal = Field(gt=0)
    interest: Decimal = Field(default=Decimal("0"), ge=0)          # interest / damages paid with it
    bank_account_id: int
    reference: str = Field(min_length=3, max_length=100)           # challan / TRRN / CIN


@router.post("/statutory-payment", status_code=201)
def statutory_payment(data: StatutoryPaymentIn, scope: Scope = Depends(require_roles(*ROLES)), db: Session = Depends(get_db)):
    """PF, ESI, PT, TDS on salary or LWF paid to the authority. Clears the matching payable; capped at what is payable."""
    bank = _bank(db, scope, data.bank_account_id)
    payable = account_by_role(db, scope, HEADS[data.head])
    left = _bal(db, scope, payable.id, data.payment_date)
    amount, extra = money(data.amount), money(data.interest)
    if amount > left:
        raise HTTPException(status_code=422, detail=f"Only {left} of {data.head} is payable at this date")
    lines = [Line(account_id=payable.id, debit=amount, memo=f"{data.head} dues")]
    if extra:
        lines.append(Line(account_id=account_by_role(db, scope, "STATUTORY_PENALTY").id, debit=extra, memo=f"Interest on {data.head}"))
    lines.append(Line(account_id=bank.id, credit=amount + extra, memo=data.reference))
    ensure_period_open(db, scope, data.payment_date)
    entry = build_journal(db, scope, entry_date=data.payment_date, voucher_type="Payment", source_type="STATUTORY_PAYMENT", source_reference=data.reference,
                          idempotency_key=f"STATUTORY_PAYMENT:{data.head}:{data.reference}", narration=f"{data.head} paid {data.reference}", lines=lines)
    audit(db, scope, "STATUTORY_PAYMENT_POSTED", "journal", entry.id, {"head": data.head, "amount": amount, "reference": data.reference})
    db.commit()
    return {"journal_id": entry.id, "status": entry.status}


@router.get("/summary")
def summary(as_of: Optional[date] = None, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    as_of = as_of or date.today()
    out = {}
    for key, role in {"SALARY": "SALARY_PAYABLE", **HEADS, "RECOVERIES": "EMPLOYEE_RECOVERIES"}.items():
        try:
            acc = account_by_role(db, scope, role)
        except HTTPException:
            out[key] = None
            continue
        out[key] = {"account": f"{acc.code} {acc.name}", "payable": _bal(db, scope, acc.id, as_of), "booked_not_approved": _pending(db, scope, acc.id)}
    return {"as_of": as_of, "balances": out}
