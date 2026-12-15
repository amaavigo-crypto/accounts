from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, selectinload

from app.core.audit import audit, raise_exception
from app.core.deps import Scope, get_scope, require_roles
from app.core.money import ZERO, money
from app.database import get_db
from app.modules.accounts_receivable.models import ARInvoice
from app.modules.client_management.models import Client
from app.modules.foundation.services import (
    account_by_role, check_approval, ensure_period_open, next_number, now, scoped_account,
)
from app.modules.ledger.services import Line, build_journal
from app.modules.parties import party_ledger_name
from app.modules.receipts.models import AdvanceApplication, Receipt, ReceiptAllocation

router = APIRouter(prefix="/api/receipts", tags=["Receipts & Advances"])


class AllocationIn(BaseModel):
    ar_invoice_id: int
    amount: Decimal = Field(gt=0)


class ReceiptIn(BaseModel):
    client_id: int
    receipt_date: date
    bank_account_id: int
    bank_reference: str = Field(min_length=3, max_length=100)
    amount_received: Decimal = Field(gt=0)
    tds_amount: Decimal = Field(default=Decimal("0"), ge=0)
    tds_section: Optional[str] = None
    bank_charges: Decimal = Field(default=Decimal("0"), ge=0)
    allocations: list[AllocationIn] = []
    notes: Optional[str] = None
    idempotency_key: str = Field(min_length=3, max_length=120)


class AdvanceApplyIn(BaseModel):
    ar_invoice_id: int
    amount: Decimal = Field(gt=0)
    application_date: date
    idempotency_key: str = Field(min_length=3, max_length=120)


def ser(r: Receipt) -> dict:
    out = {f: getattr(r, f) for f in ["id", "client_id", "receipt_number", "receipt_date", "bank_account_id", "bank_reference",
                                       "amount_received", "tds_amount", "tds_section", "bank_charges", "gross_amount",
                                       "allocated_amount", "advance_amount", "advance_applied", "status", "notes", "journal_id",
                                       "created_by", "approved_by", "approved_at"]}
    out["allocations"] = [{"ar_invoice_id": a.ar_invoice_id, "amount": a.amount} for a in r.allocations]
    out["advance_available"] = r.advance_amount - r.advance_applied
    return out


def _open_item(db, scope, ar_id, client_id, lock=False) -> ARInvoice:
    q = db.query(ARInvoice).filter(ARInvoice.id == ar_id, ARInvoice.company_id == scope.company_id)
    if lock:
        q = q.with_for_update()
    ar = q.first()
    if not ar or ar.client_id != client_id:
        raise HTTPException(status_code=422, detail=f"Invoice {ar_id} not found for this client")
    if ar.currency != "INR":
        raise HTTPException(status_code=422, detail=f"Invoice {ar.invoice_number} is in {ar.currency}; use the foreign remittance flow")
    if ar.status == "CANCELLED":
        raise HTTPException(status_code=422, detail=f"Invoice {ar.invoice_number} is cancelled")
    return ar


@router.post("", status_code=201)
def create(data: ReceiptIn, scope: Scope = Depends(require_roles("ACCOUNTS", "FINANCE_REVIEWER")), db: Session = Depends(get_db)):
    existing = db.query(Receipt).filter(Receipt.company_id == scope.company_id, Receipt.idempotency_key == data.idempotency_key).first()
    if existing:
        return ser(existing)
    if db.query(Receipt).filter(Receipt.company_id == scope.company_id, Receipt.bank_reference == data.bank_reference.strip(),
                                Receipt.status != "REJECTED").first():
        raise HTTPException(status_code=409, detail="A receipt with this bank reference already exists")
    client = db.query(Client).filter(Client.id == data.client_id, Client.company_id == scope.company_id).first()
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")
    bank = scoped_account(db, scope, data.bank_account_id)
    if not bank.is_bank:
        raise HTTPException(status_code=422, detail="Selected account is not a bank account")
    gross = money(data.amount_received) + money(data.tds_amount) + money(data.bank_charges)
    seen, allocated = set(), ZERO
    for a in data.allocations:
        if a.ar_invoice_id in seen:
            raise HTTPException(status_code=422, detail="Duplicate invoice in allocations")
        seen.add(a.ar_invoice_id)
        ar = _open_item(db, scope, a.ar_invoice_id, client.id)
        if money(a.amount) > Decimal(ar.outstanding_amount):
            raise HTTPException(status_code=422, detail=f"Allocation exceeds outstanding on {ar.invoice_number}")
        allocated += money(a.amount)
    if allocated > gross:
        raise HTTPException(status_code=422, detail="Allocations exceed receipt amount (bank + TDS + charges)")
    if data.tds_amount and not data.tds_section:
        raise HTTPException(status_code=422, detail="TDS section/category is required when TDS is deducted")
    r = Receipt(tenant_id=scope.tenant_id, company_id=scope.company_id, client_id=client.id, idempotency_key=data.idempotency_key,
                receipt_date=data.receipt_date, bank_account_id=bank.id, bank_reference=data.bank_reference.strip(),
                amount_received=money(data.amount_received), tds_amount=money(data.tds_amount), tds_section=data.tds_section,
                bank_charges=money(data.bank_charges), gross_amount=gross, allocated_amount=allocated,
                advance_amount=gross - allocated, notes=data.notes, created_by=scope.actor)
    r.allocations = [ReceiptAllocation(ar_invoice_id=a.ar_invoice_id, amount=money(a.amount)) for a in data.allocations]
    db.add(r)
    db.flush()
    audit(db, scope, "RECEIPT_CREATED", "receipt", r.id, {"gross": gross, "allocated": allocated})
    db.commit()
    return ser(r)


@router.get("")
def list_receipts(client_id: Optional[int] = None, status: Optional[str] = None, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    q = db.query(Receipt).options(selectinload(Receipt.allocations)).filter(Receipt.company_id == scope.company_id)
    if client_id:
        q = q.filter(Receipt.client_id == client_id)
    if status:
        q = q.filter(Receipt.status == status)
    return [ser(r) for r in q.order_by(Receipt.id.desc()).limit(500)]


@router.post("/{receipt_id}/approve")
def approve(receipt_id: int, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    r = db.query(Receipt).filter(Receipt.id == receipt_id, Receipt.company_id == scope.company_id).with_for_update().first()
    if not r:
        raise HTTPException(status_code=404, detail="Receipt not found")
    if r.status != "PENDING_APPROVAL":
        raise HTTPException(status_code=409, detail=f"Receipt is {r.status}")
    check_approval(db, scope, "RECEIPT", r.gross_amount, r.created_by)
    ensure_period_open(db, scope, r.receipt_date)
    party = party_ledger_name(db, scope, "CLIENT", r.client_id)
    receivable = account_by_role(db, scope, "RECEIVABLE")
    lines = [Line(account_id=r.bank_account_id, debit=r.amount_received, memo=f"UTR {r.bank_reference}")]
    if r.tds_amount:
        lines.append(Line(account_id=account_by_role(db, scope, "TDS_RECEIVABLE").id, debit=r.tds_amount, memo=f"TDS {r.tds_section}"))
    if r.bank_charges:
        lines.append(Line(account_id=account_by_role(db, scope, "BANK_CHARGES").id, debit=r.bank_charges))
    # Re-validate against current balances under row locks (concurrent allocations).
    for a in r.allocations:
        ar = _open_item(db, scope, a.ar_invoice_id, r.client_id, lock=True)
        if a.amount > Decimal(ar.outstanding_amount):
            raise HTTPException(status_code=409, detail=f"{ar.invoice_number} outstanding changed; re-allocate this receipt")
        ar.amount_received = Decimal(ar.amount_received) + a.amount
        ar.outstanding_amount = Decimal(ar.outstanding_amount) - a.amount
        if ar.outstanding_amount <= 0:
            ar.status = "PAID"
        lines.append(Line(account_id=receivable.id, credit=a.amount, party_type="CLIENT", party_id=r.client_id,
                          party_ledger_name=party, bill_reference=ar.invoice_number, bill_type="AGAINST"))
    r.receipt_number = next_number(db, scope, "RECEIPT", r.receipt_date)
    if r.advance_amount:
        lines.append(Line(account_id=account_by_role(db, scope, "CUSTOMER_ADVANCE").id, credit=r.advance_amount, party_type="CLIENT",
                          party_id=r.client_id, party_ledger_name=party, bill_reference=r.receipt_number, bill_type="ADVANCE"))
    entry = build_journal(db, scope, entry_date=r.receipt_date, lines=lines, voucher_type="Receipt", source_type="RECEIPT",
                          source_id=r.id, source_reference=r.receipt_number, idempotency_key=f"RECEIPT:{r.id}",
                          narration=f"Receipt {r.receipt_number} UTR {r.bank_reference}", status="APPROVED", approved_by=scope.actor)
    r.status, r.approved_by, r.approved_at, r.journal_id = "APPROVED", scope.actor, now(), entry.id
    if r.advance_amount:
        raise_exception(db, scope.tenant_id, scope.company_id, "GST_ON_ADVANCE_REVIEW",
                        f"Receipt {r.receipt_number} holds an advance of {r.advance_amount}. Evaluate GST time of supply on this advance.",
                        severity="MEDIUM", owner_role="CA", entity_type="receipt", entity_id=r.id)
    if r.tds_amount:
        raise_exception(db, scope.tenant_id, scope.company_id, "TDS_CREDIT_TO_VERIFY",
                        f"Receipt {r.receipt_number}: verify TDS {r.tds_amount} ({r.tds_section}) against Form 26AS/AIS and collect the certificate.",
                        severity="LOW", owner_role="ACCOUNTS", entity_type="receipt", entity_id=r.id)
    audit(db, scope, "RECEIPT_APPROVED", "receipt", r.id, {"number": r.receipt_number, "journal_id": entry.id})
    db.commit()
    return ser(r)


@router.post("/{receipt_id}/reject")
def reject(receipt_id: int, scope: Scope = Depends(require_roles("APPROVER", "FINANCE_REVIEWER")), db: Session = Depends(get_db)):
    r = db.query(Receipt).filter(Receipt.id == receipt_id, Receipt.company_id == scope.company_id).with_for_update().first()
    if not r or r.status != "PENDING_APPROVAL":
        raise HTTPException(status_code=404, detail="Pending receipt not found")
    r.status = "REJECTED"
    audit(db, scope, "RECEIPT_REJECTED", "receipt", r.id)
    db.commit()
    return ser(r)


@router.post("/{receipt_id}/apply-advance")
def apply_advance(receipt_id: int, data: AdvanceApplyIn, scope: Scope = Depends(require_roles("APPROVER")), db: Session = Depends(get_db)):
    """Moves a held advance onto an invoice. Booked immediately but needs a
    different approver than the receipt's creator."""
    existing = db.query(AdvanceApplication).filter(AdvanceApplication.company_id == scope.company_id,
                                                   AdvanceApplication.idempotency_key == data.idempotency_key).first()
    if existing:
        return {"id": existing.id, "journal_id": existing.journal_id}
    r = db.query(Receipt).filter(Receipt.id == receipt_id, Receipt.company_id == scope.company_id).with_for_update().first()
    if not r or r.status != "APPROVED":
        raise HTTPException(status_code=404, detail="Approved receipt not found")
    available = Decimal(r.advance_amount) - Decimal(r.advance_applied)
    amount = money(data.amount)
    if amount > available:
        raise HTTPException(status_code=422, detail=f"Only {available} advance available")
    ar = _open_item(db, scope, data.ar_invoice_id, r.client_id, lock=True)
    if amount > Decimal(ar.outstanding_amount):
        raise HTTPException(status_code=422, detail="Amount exceeds invoice outstanding")
    check_approval(db, scope, "ADVANCE_APPLICATION", amount, r.created_by)
    party = party_ledger_name(db, scope, "CLIENT", r.client_id)
    app_row = AdvanceApplication(tenant_id=scope.tenant_id, company_id=scope.company_id, receipt_id=r.id, ar_invoice_id=ar.id,
                                 amount=amount, application_date=data.application_date, idempotency_key=data.idempotency_key,
                                 created_by=scope.actor)
    db.add(app_row)
    db.flush()
    entry = build_journal(db, scope, entry_date=data.application_date, voucher_type="Journal", source_type="ADVANCE_APPLICATION",
                          source_id=app_row.id, source_reference=ar.invoice_number, idempotency_key=f"ADVANCE_APPLICATION:{app_row.id}",
                          narration=f"Advance {r.receipt_number} applied to {ar.invoice_number}", status="APPROVED", approved_by=scope.actor,
                          lines=[Line(account_id=account_by_role(db, scope, "CUSTOMER_ADVANCE").id, debit=amount, party_type="CLIENT",
                                      party_id=r.client_id, party_ledger_name=party, bill_reference=r.receipt_number, bill_type="AGAINST"),
                                 Line(account_id=account_by_role(db, scope, "RECEIVABLE").id, credit=amount, party_type="CLIENT",
                                      party_id=r.client_id, party_ledger_name=party, bill_reference=ar.invoice_number, bill_type="AGAINST")])
    app_row.journal_id = entry.id
    r.advance_applied = Decimal(r.advance_applied) + amount
    ar.amount_received = Decimal(ar.amount_received) + amount
    ar.outstanding_amount = Decimal(ar.outstanding_amount) - amount
    if ar.outstanding_amount <= 0:
        ar.status = "PAID"
    audit(db, scope, "ADVANCE_APPLIED", "receipt", r.id, {"invoice": ar.invoice_number, "amount": amount})
    db.commit()
    return {"id": app_row.id, "journal_id": entry.id, "advance_available": Decimal(r.advance_amount) - Decimal(r.advance_applied)}


@router.get("/advances")
def advances(client_id: Optional[int] = None, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    q = db.query(Receipt).filter(Receipt.company_id == scope.company_id, Receipt.status == "APPROVED",
                                 Receipt.advance_amount > Receipt.advance_applied)
    if client_id:
        q = q.filter(Receipt.client_id == client_id)
    return [{"receipt_id": r.id, "receipt_number": r.receipt_number, "client_id": r.client_id, "receipt_date": r.receipt_date,
             "available": r.advance_amount - r.advance_applied} for r in q.order_by(Receipt.receipt_date)]


@router.get("/tds-receivable")
def tds_register(scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    rows = db.query(Receipt).filter(Receipt.company_id == scope.company_id, Receipt.status == "APPROVED", Receipt.tds_amount > 0).order_by(Receipt.receipt_date)
    return [{"receipt_number": r.receipt_number, "receipt_date": r.receipt_date, "client_id": r.client_id,
             "tds_section": r.tds_section, "tds_amount": r.tds_amount, "bank_reference": r.bank_reference} for r in rows]
