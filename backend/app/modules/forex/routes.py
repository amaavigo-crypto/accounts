from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.audit import audit, raise_exception
from app.core.deps import Scope, get_scope, require_roles
from app.core.money import ZERO, money
from app.database import get_db
from app.modules.accounts_receivable.models import ARInvoice
from app.modules.forex.models import ExchangeRate, ForexRemittance
from app.modules.forex.services import book_value_for, rate_on, settled_book_value
from app.modules.foundation.services import (
    account_by_role, check_approval, ensure_period_open, get_company, next_number, now, scoped_account,
)
from app.modules.ledger.services import Line, build_journal
from app.modules.parties import party_ledger_name
from app.modules.tax_invoices.models import TaxInvoice

router = APIRouter(prefix="/api/forex", tags=["Forex & Remittance"])


class RateIn(BaseModel):
    currency: str = Field(min_length=3, max_length=3)
    rate_date: date
    rate: Decimal = Field(gt=0)
    source: Optional[str] = None


class RemittanceIn(BaseModel):
    ar_invoice_id: int
    receipt_date: date
    bank_account_id: int
    bank_reference: str = Field(min_length=3, max_length=100)
    foreign_amount: Decimal = Field(gt=0)
    inr_received: Decimal = Field(gt=0)
    bank_charges: Decimal = Field(default=Decimal("0"), ge=0)
    firc_number: Optional[str] = None
    firc_date: Optional[date] = None
    purpose_code: Optional[str] = Field(default=None, max_length=10)
    notes: Optional[str] = None
    idempotency_key: str = Field(min_length=3, max_length=120)


class FircIn(BaseModel):
    firc_number: str = Field(min_length=3, max_length=60)
    firc_date: date
    purpose_code: Optional[str] = Field(default=None, max_length=10)


def ser(r: ForexRemittance) -> dict:
    return {f: getattr(r, f) for f in ["id", "client_id", "ar_invoice_id", "receipt_number", "receipt_date", "bank_account_id",
                                        "bank_reference", "currency", "foreign_amount", "inr_received", "bank_charges", "book_value",
                                        "fx_difference", "effective_rate", "firc_number", "firc_date", "purpose_code", "notes",
                                        "status", "journal_id", "created_by", "approved_by", "approved_at"]}


# ---------------- rates ----------------

@router.post("/rates", status_code=201)
def save_rate(data: RateIn, scope: Scope = Depends(require_roles("ACCOUNTS", "FINANCE_REVIEWER")), db: Session = Depends(get_db)):
    cur = data.currency.upper()
    if cur == "INR":
        raise HTTPException(status_code=422, detail="INR needs no rate")
    row = db.query(ExchangeRate).filter(ExchangeRate.company_id == scope.company_id, ExchangeRate.currency == cur,
                                        ExchangeRate.rate_date == data.rate_date).first()
    if row:
        row.rate, row.source = data.rate, data.source
    else:
        row = ExchangeRate(tenant_id=scope.tenant_id, company_id=scope.company_id, currency=cur, rate_date=data.rate_date,
                           rate=data.rate, source=data.source, created_by=scope.actor)
        db.add(row)
    db.flush()
    audit(db, scope, "EXCHANGE_RATE_SAVED", "exchange_rate", row.id, {"currency": cur, "date": data.rate_date, "rate": data.rate})
    db.commit()
    return {"id": row.id, "currency": cur, "rate_date": row.rate_date, "rate": row.rate, "source": row.source}


@router.get("/rates")
def list_rates(currency: Optional[str] = None, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    q = db.query(ExchangeRate).filter(ExchangeRate.company_id == scope.company_id)
    if currency:
        q = q.filter(ExchangeRate.currency == currency.upper())
    return [{"id": r.id, "currency": r.currency, "rate_date": r.rate_date, "rate": r.rate, "source": r.source}
            for r in q.order_by(ExchangeRate.rate_date.desc()).limit(500)]


@router.get("/rate-on")
def get_rate_on(currency: str, on: date, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    return {"currency": currency.upper(), "on": on, "rate": rate_on(db, scope.company_id, currency, on)}


# ---------------- open foreign invoices ----------------

def _open_foreign(db, scope, client_id=None):
    q = db.query(ARInvoice, TaxInvoice).join(TaxInvoice, TaxInvoice.ar_invoice_id == ARInvoice.id).filter(
        ARInvoice.company_id == scope.company_id, ARInvoice.currency != "INR", ARInvoice.outstanding_amount > 0,
        ARInvoice.status != "CANCELLED")
    if client_id:
        q = q.filter(ARInvoice.client_id == client_id)
    return q.order_by(ARInvoice.due_date).all()


@router.get("/open-invoices")
def open_invoices(client_id: Optional[int] = None, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    out = []
    for ar, ti in _open_foreign(db, scope, client_id):
        base_left = money(ti.grand_total_base) - settled_book_value(db, ar.id)
        out.append({"ar_invoice_id": ar.id, "invoice_number": ar.invoice_number, "client_id": ar.client_id, "client_name": ar.client_name,
                    "currency": ar.currency, "invoice_date": ar.invoice_date, "due_date": ar.due_date,
                    "outstanding_foreign": ar.outstanding_amount, "booked_rate": ti.exchange_rate, "carrying_inr": base_left})
    return out


# ---------------- remittances ----------------

def _validated(db, scope, data):
    ar = db.query(ARInvoice).filter(ARInvoice.id == data.ar_invoice_id, ARInvoice.company_id == scope.company_id).with_for_update().first()
    if not ar:
        raise HTTPException(status_code=404, detail="Invoice not found")
    if ar.currency == "INR":
        raise HTTPException(status_code=422, detail="This is an INR invoice: use Receipts & Advances")
    if ar.status == "CANCELLED":
        raise HTTPException(status_code=422, detail="Invoice is cancelled")
    ti = db.query(TaxInvoice).filter(TaxInvoice.ar_invoice_id == ar.id, TaxInvoice.company_id == scope.company_id).first()
    if not ti:
        raise HTTPException(status_code=422, detail="No tax invoice is linked to this receivable")
    if money(data.foreign_amount) > money(ar.outstanding_amount):
        raise HTTPException(status_code=422, detail=f"Amount exceeds the outstanding {ar.currency} {ar.outstanding_amount}")
    return ar, ti


@router.post("/remittances", status_code=201)
def create_remittance(data: RemittanceIn, scope: Scope = Depends(require_roles("ACCOUNTS", "FINANCE_REVIEWER")), db: Session = Depends(get_db)):
    existing = db.query(ForexRemittance).filter(ForexRemittance.company_id == scope.company_id,
                                                ForexRemittance.idempotency_key == data.idempotency_key).first()
    if existing:
        return ser(existing)
    if db.query(ForexRemittance).filter(ForexRemittance.company_id == scope.company_id, ForexRemittance.bank_reference == data.bank_reference.strip(),
                                        ForexRemittance.status != "REJECTED").first():
        raise HTTPException(status_code=409, detail="A remittance with this bank reference already exists")
    ar, ti = _validated(db, scope, data)
    bank = scoped_account(db, scope, data.bank_account_id)
    if not bank.is_bank:
        raise HTTPException(status_code=422, detail="Selected account is not a bank account")
    settled = money(data.inr_received) + money(data.bank_charges)
    r = ForexRemittance(
        tenant_id=scope.tenant_id, company_id=scope.company_id, client_id=ar.client_id, ar_invoice_id=ar.id,
        idempotency_key=data.idempotency_key, receipt_date=data.receipt_date, bank_account_id=bank.id,
        bank_reference=data.bank_reference.strip(), currency=ar.currency, foreign_amount=money(data.foreign_amount),
        inr_received=money(data.inr_received), bank_charges=money(data.bank_charges),
        effective_rate=(settled / money(data.foreign_amount)).quantize(Decimal("0.000001")),
        firc_number=data.firc_number, firc_date=data.firc_date, purpose_code=data.purpose_code, notes=data.notes,
        book_value=book_value_for(db, ar, ti, money(data.foreign_amount)), created_by=scope.actor)
    r.fx_difference = settled - r.book_value
    db.add(r)
    db.flush()
    audit(db, scope, "FOREX_REMITTANCE_CREATED", "forex_remittance", r.id, {"foreign": r.foreign_amount, "inr": r.inr_received})
    db.commit()
    return ser(r)


@router.get("/remittances")
def list_remittances(status: Optional[str] = None, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    q = db.query(ForexRemittance).filter(ForexRemittance.company_id == scope.company_id)
    if status:
        q = q.filter(ForexRemittance.status == status)
    return [ser(r) for r in q.order_by(ForexRemittance.id.desc()).limit(500)]


@router.post("/remittances/{rid}/approve")
def approve_remittance(rid: int, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    r = db.query(ForexRemittance).filter(ForexRemittance.id == rid, ForexRemittance.company_id == scope.company_id).with_for_update().first()
    if not r:
        raise HTTPException(status_code=404, detail="Remittance not found")
    if r.status != "PENDING_APPROVAL":
        raise HTTPException(status_code=409, detail=f"Remittance is {r.status}")
    check_approval(db, scope, "RECEIPT", r.inr_received + r.bank_charges, r.created_by)
    ensure_period_open(db, scope, r.receipt_date)
    ar = db.query(ARInvoice).filter(ARInvoice.id == r.ar_invoice_id).with_for_update().one()
    ti = db.query(TaxInvoice).filter(TaxInvoice.ar_invoice_id == ar.id).one()
    if money(r.foreign_amount) > money(ar.outstanding_amount):
        raise HTTPException(status_code=409, detail="Outstanding changed since this remittance was entered; reject and re-enter it")
    # Recompute under the lock: earlier approvals may have changed the remaining carrying value.
    r.book_value = book_value_for(db, ar, ti, money(r.foreign_amount))
    settled = money(r.inr_received) + money(r.bank_charges)
    r.fx_difference = settled - r.book_value
    party = party_ledger_name(db, scope, "CLIENT", r.client_id)
    lines = [Line(account_id=r.bank_account_id, debit=r.inr_received, memo=f"FX receipt {r.bank_reference}")]
    if r.bank_charges:
        lines.append(Line(account_id=account_by_role(db, scope, "BANK_CHARGES").id, debit=r.bank_charges, memo="Bank charges on foreign remittance"))
    lines.append(Line(account_id=account_by_role(db, scope, "RECEIVABLE").id, credit=r.book_value, party_type="CLIENT", party_id=r.client_id,
                      party_ledger_name=party, bill_reference=ar.invoice_number, bill_type="AGAINST"))
    if r.fx_difference > 0:
        lines.append(Line(account_id=account_by_role(db, scope, "FOREX_GAIN").id, credit=r.fx_difference, memo="Realised exchange gain"))
    elif r.fx_difference < 0:
        lines.append(Line(account_id=account_by_role(db, scope, "FOREX_LOSS").id, debit=-r.fx_difference, memo="Realised exchange loss"))
    r.receipt_number = next_number(db, scope, "RECEIPT", r.receipt_date)
    entry = build_journal(db, scope, entry_date=r.receipt_date, lines=lines, voucher_type="Receipt", source_type="FOREX_RECEIPT",
                          source_id=r.id, source_reference=r.receipt_number, idempotency_key=f"FOREX_RECEIPT:{r.id}",
                          narration=f"Foreign remittance {r.receipt_number} for {ar.invoice_number} ({r.currency} {r.foreign_amount})",
                          currency="INR", status="APPROVED", approved_by=scope.actor)
    ar.amount_received = Decimal(ar.amount_received) + r.foreign_amount
    ar.outstanding_amount = Decimal(ar.outstanding_amount) - r.foreign_amount
    if ar.outstanding_amount <= 0:
        ar.status = "PAID"
    r.status, r.approved_by, r.approved_at, r.journal_id = "APPROVED", scope.actor, now(), entry.id
    if not r.firc_number:
        raise_exception(db, scope.tenant_id, scope.company_id, "FIRC_PENDING",
                        f"Remittance {r.receipt_number} ({r.currency} {r.foreign_amount}): record the FIRC/FIRA from the bank. It is the proof of export realisation.",
                        severity="LOW", owner_role="ACCOUNTS", entity_type="forex_remittance", entity_id=r.id)
    audit(db, scope, "FOREX_REMITTANCE_APPROVED", "forex_remittance", r.id, {"journal_id": entry.id, "fx_difference": r.fx_difference})
    db.commit()
    return ser(r)


@router.post("/remittances/{rid}/reject")
def reject_remittance(rid: int, scope: Scope = Depends(require_roles("APPROVER", "FINANCE_REVIEWER")), db: Session = Depends(get_db)):
    r = db.query(ForexRemittance).filter(ForexRemittance.id == rid, ForexRemittance.company_id == scope.company_id).with_for_update().first()
    if not r or r.status != "PENDING_APPROVAL":
        raise HTTPException(status_code=404, detail="Pending remittance not found")
    r.status = "REJECTED"
    audit(db, scope, "FOREX_REMITTANCE_REJECTED", "forex_remittance", r.id)
    db.commit()
    return ser(r)


@router.post("/remittances/{rid}/firc")
def record_firc(rid: int, data: FircIn, scope: Scope = Depends(require_roles("ACCOUNTS", "FINANCE_REVIEWER")), db: Session = Depends(get_db)):
    r = db.query(ForexRemittance).filter(ForexRemittance.id == rid, ForexRemittance.company_id == scope.company_id).first()
    if not r or r.status == "REJECTED":
        raise HTTPException(status_code=404, detail="Remittance not found")
    r.firc_number, r.firc_date, r.purpose_code = data.firc_number, data.firc_date, data.purpose_code or r.purpose_code
    audit(db, scope, "FIRC_RECORDED", "forex_remittance", r.id, {"firc": data.firc_number})
    db.commit()
    return ser(r)


# ---------------- reports ----------------

@router.get("/revaluation")
def revaluation(as_of: date, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    """UNREALISED gain/loss on open foreign-currency invoices at the closing rate. REPORT ONLY: nothing is posted.
    The accounting treatment (AS 11 / Ind AS 21) is for the CA to decide."""
    rows, total = [], ZERO
    for ar, ti in _open_foreign(db, scope):
        if ar.invoice_date > as_of:
            continue
        carrying = money(ti.grand_total_base) - settled_book_value(db, ar.id)
        rate = rate_on(db, scope.company_id, ar.currency, as_of)
        row = {"invoice_number": ar.invoice_number, "client_name": ar.client_name, "currency": ar.currency,
               "outstanding_foreign": ar.outstanding_amount, "carrying_inr": carrying, "closing_rate": rate}
        if rate is None:
            row.update(revalued_inr=None, unrealised=None, note=f"No {ar.currency} rate stored near {as_of}")
        else:
            revalued = money(Decimal(ar.outstanding_amount) * rate)
            row.update(revalued_inr=revalued, unrealised=revalued - carrying)
            total += revalued - carrying
        rows.append(row)
    return {"as_of": as_of, "rows": rows, "total_unrealised": total,
            "note": "Report only. Nothing is posted to the books; the CA decides the treatment at period end."}


@router.get("/lut-check")
def lut_check(scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    """Export invoices raised under LUT must fall inside the LUT's validity. Lists the ones that do not."""
    co = get_company(db, scope)
    rows = db.query(TaxInvoice).filter(TaxInvoice.company_id == scope.company_id, TaxInvoice.supply_type == "EXPORT_LUT",
                                       TaxInvoice.status.in_(["APPROVED", "ISSUED"])).order_by(TaxInvoice.invoice_date).all()
    problems = []
    for i in rows:
        if not co.lut_number:
            why = "No LUT number is recorded for this company"
        elif co.lut_valid_from and i.invoice_date < co.lut_valid_from:
            why = f"Invoice date is before the LUT start ({co.lut_valid_from})"
        elif co.lut_valid_to and i.invoice_date > co.lut_valid_to:
            why = f"Invoice date is after the LUT expiry ({co.lut_valid_to})"
        else:
            continue
        problems.append({"invoice_id": i.id, "invoice_number": i.invoice_number, "invoice_date": i.invoice_date, "client_name": i.client_name, "problem": why})
    return {"lut_number": co.lut_number, "valid_from": co.lut_valid_from, "valid_to": co.lut_valid_to,
            "export_invoices_checked": len(rows), "problems": problems}
