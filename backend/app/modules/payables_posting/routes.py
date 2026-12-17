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
from app.modules.accounts_payable.models import VendorBill, VendorPayment
from app.modules.foundation.services import (
    account_by_role, approval_problem, check_approval, ensure_period_open, get_company, now, scoped_account,
)
from app.modules.invoice_processing.models import InvoiceDocument
from app.modules.ledger.services import Line, build_journal
from app.modules.parties import party_ledger_name
from app.modules.payables_posting.models import BillPostingRequest

router = APIRouter(prefix="/api/payables-posting", tags=["Accounts Payable Posting"])


class BillPostIn(BaseModel):
    expense_account_id: int
    cgst: Decimal = Field(default=Decimal("0"), ge=0)
    sgst: Decimal = Field(default=Decimal("0"), ge=0)
    igst: Decimal = Field(default=Decimal("0"), ge=0)
    tds_amount: Decimal = Field(default=Decimal("0"), ge=0)
    tds_section: Optional[str] = None
    cost_centre: Optional[str] = None
    notes: Optional[str] = None


class PaymentPostIn(BaseModel):
    bank_account_id: int
    notes: Optional[str] = None


def ser(r: BillPostingRequest):
    return {f: getattr(r, f) for f in ["id", "kind", "vendor_bill_id", "vendor_payment_id", "expense_account_id", "bank_account_id",
                                        "cgst", "sgst", "igst", "tds_amount", "tds_section", "cost_centre", "status", "notes",
                                        "journal_id", "created_by", "approved_by", "approved_at"]}


def _pending_exists(db, field, value):
    return db.query(BillPostingRequest).filter(field == value, BillPostingRequest.status.in_(["PENDING_APPROVAL", "POSTED"])).first()


@router.post("/bills/{bill_id}", status_code=201)
def request_bill_posting(bill_id: int, data: BillPostIn, scope: Scope = Depends(require_roles("ACCOUNTS", "FINANCE_REVIEWER")), db: Session = Depends(get_db)):
    bill = db.query(VendorBill).filter(VendorBill.id == bill_id, VendorBill.company_id == scope.company_id).first()
    if not bill or bill.status == "CANCELLED":
        raise HTTPException(status_code=404, detail="Active vendor bill not found")
    if bill.currency and bill.currency != "INR":
        raise HTTPException(status_code=422, detail="Foreign-currency bills go through the outward remittance flow")
    if _pending_exists(db, BillPostingRequest.vendor_bill_id, bill.id):
        raise HTTPException(status_code=409, detail="Bill already posted or awaiting approval")
    acc = scoped_account(db, scope, data.expense_account_id)
    if acc.account_type not in {"EXPENSE", "ASSET"}:
        raise HTTPException(status_code=422, detail="Debit account must be an expense or (for capital purchases) an asset")
    tax = money(data.cgst) + money(data.sgst) + money(data.igst)
    if tax != money(bill.tax_amount):
        raise HTTPException(status_code=422, detail=f"CGST+SGST+IGST ({tax}) must equal the bill tax amount ({bill.tax_amount})")
    if data.igst and (data.cgst or data.sgst):
        raise HTTPException(status_code=422, detail="Use either IGST or CGST+SGST")
    if data.cgst != data.sgst:
        raise HTTPException(status_code=422, detail="CGST and SGST must be equal")
    if data.tds_amount and not data.tds_section:
        raise HTTPException(status_code=422, detail="TDS section required")
    if money(data.tds_amount) >= money(bill.total_amount):
        raise HTTPException(status_code=422, detail="TDS cannot exceed the bill total")
    paid = sum((p.amount for p in bill.payments), ZERO)
    if paid > money(bill.total_amount) - money(data.tds_amount):
        raise HTTPException(status_code=422, detail="Payments already exceed bill total less TDS")
    req = BillPostingRequest(tenant_id=scope.tenant_id, company_id=scope.company_id, kind="BILL", vendor_bill_id=bill.id,
                             expense_account_id=acc.id, cgst=money(data.cgst), sgst=money(data.sgst), igst=money(data.igst),
                             tds_amount=money(data.tds_amount), tds_section=data.tds_section, cost_centre=data.cost_centre,
                             notes=data.notes, created_by=scope.actor)
    db.add(req)
    db.flush()
    audit(db, scope, "BILL_POSTING_REQUESTED", "vendor_bill", bill.id, ser(req))
    db.commit()
    return ser(req)


@router.post("/payments/{payment_id}", status_code=201)
def request_payment_posting(payment_id: int, data: PaymentPostIn, scope: Scope = Depends(require_roles("ACCOUNTS", "FINANCE_REVIEWER")), db: Session = Depends(get_db)):
    pay = db.query(VendorPayment).filter(VendorPayment.id == payment_id, VendorPayment.company_id == scope.company_id).first()
    if not pay:
        raise HTTPException(status_code=404, detail="Vendor payment not found")
    if not pay.bill.journal_id:
        raise HTTPException(status_code=409, detail="Post the vendor bill before its payment")
    if _pending_exists(db, BillPostingRequest.vendor_payment_id, pay.id):
        raise HTTPException(status_code=409, detail="Payment already posted or awaiting approval")
    bank = scoped_account(db, scope, data.bank_account_id)
    if not bank.is_bank:
        raise HTTPException(status_code=422, detail="Not a bank account")
    req = BillPostingRequest(tenant_id=scope.tenant_id, company_id=scope.company_id, kind="PAYMENT", vendor_payment_id=pay.id,
                             vendor_bill_id=pay.bill_id, bank_account_id=bank.id, notes=data.notes, created_by=scope.actor)
    db.add(req)
    db.flush()
    audit(db, scope, "PAYMENT_POSTING_REQUESTED", "vendor_payment", pay.id, ser(req))
    db.commit()
    return ser(req)


class PayIn(BaseModel):
    amount: Decimal = Field(gt=0)
    payment_date: date
    bank_account_id: int
    payment_method: str = "Bank Transfer"
    reference: Optional[str] = Field(default=None, max_length=100)
    notes: Optional[str] = None


def _bill(db, scope, bill_id, lock=False) -> VendorBill:
    q = db.query(VendorBill).filter(VendorBill.id == bill_id, VendorBill.company_id == scope.company_id)
    bill = (q.with_for_update() if lock else q).first()
    if not bill:
        raise HTTPException(status_code=404, detail="Vendor bill not found")
    return bill


def _suggestion(db, scope, bill: VendorBill, doc: InvoiceDocument | None) -> dict:
    """Pre-fills the booking form from fixed rules: GST split, and the account and TDS used on this vendor's last booked bill.
    Only a suggestion: the preparer checks it and a second person approves it."""
    tax = money(bill.tax_amount)
    out = {"expense_account_id": None, "cost_centre": None, "cgst": ZERO, "sgst": ZERO, "igst": ZERO, "gst_source": None,
           "tds_amount": ZERO, "tds_section": None, "tds_rate": None, "from_bill": None}
    read = (doc.reviewed_data or {}) if doc else {}
    parts = [money(read.get(k) or 0) for k in ("cgst_amount", "sgst_amount", "igst_amount")]
    vendor = bill.vendor
    state = vendor.state_code or ((vendor.gstin or "")[:2] if (vendor.gstin or "")[:2].isdigit() else None)
    home = get_company(db, scope).state_code
    if not tax:
        out["gst_source"] = "NO_TAX"
    elif sum(parts, ZERO) == tax:
        out.update(cgst=parts[0], sgst=parts[1], igst=parts[2], gst_source="BILL")
    elif state and home and state != home:
        out.update(igst=tax, gst_source="STATE")
    elif state and home and money(tax / 2) * 2 == tax:
        out.update(cgst=money(tax / 2), sgst=money(tax / 2), gst_source="STATE")
    last = db.query(BillPostingRequest, VendorBill).join(VendorBill, VendorBill.id == BillPostingRequest.vendor_bill_id).filter(
        BillPostingRequest.company_id == scope.company_id, BillPostingRequest.kind == "BILL", BillPostingRequest.status == "POSTED",
        VendorBill.vendor_id == bill.vendor_id, VendorBill.id != bill.id).order_by(BillPostingRequest.id.desc()).first()
    if last:
        req, old = last
        out.update(expense_account_id=req.expense_account_id, cost_centre=req.cost_centre, from_bill=old.bill_number)
        if req.tds_amount and old.subtotal:
            rate = Decimal(req.tds_amount) / Decimal(old.subtotal)
            out.update(tds_amount=money(Decimal(bill.subtotal) * rate), tds_section=req.tds_section,
                       tds_rate=(rate * 100).quantize(Decimal("0.01")))
    return out


@router.get("/bills/{bill_id}/workflow")
def bill_workflow(bill_id: int, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    """Everything the bill page needs beyond the bill itself: suggested booking, approval requests, the uploaded file."""
    bill = _bill(db, scope, bill_id)
    doc = db.query(InvoiceDocument).filter(InvoiceDocument.company_id == scope.company_id,
                                           InvoiceDocument.approved_vendor_bill_id == bill.id).first()
    reqs = []
    for r in db.query(BillPostingRequest).filter(BillPostingRequest.company_id == scope.company_id,
                                                 BillPostingRequest.vendor_bill_id == bill.id).order_by(BillPostingRequest.id.desc()):
        row = ser(r)
        if r.kind == "PAYMENT":
            pay = db.get(VendorPayment, r.vendor_payment_id) if r.vendor_payment_id else None
            amount, txn = (pay.amount if pay else ZERO), "VENDOR_PAYMENT"
        else:
            amount, txn = bill.total_amount, "VENDOR_BILL"
        problem = approval_problem(db, scope, txn, amount, r.created_by) if r.status == "PENDING_APPROVAL" else None
        reqs.append({**row, "amount": amount, "can_approve": r.status == "PENDING_APPROVAL" and problem is None, "reason": problem,
                     "own": r.created_by == scope.actor})
    return {"suggestion": _suggestion(db, scope, bill, doc), "requests": reqs,
            "document": {"id": doc.id, "filename": doc.original_filename, "pages": doc.page_count} if doc else None}


@router.post("/bills/{bill_id}/pay", status_code=201)
def pay_bill(bill_id: int, data: PayIn, scope: Scope = Depends(require_roles("ACCOUNTS", "FINANCE_REVIEWER")), db: Session = Depends(get_db)):
    """Records the payment and asks for approval in one step."""
    bill = _bill(db, scope, bill_id, lock=True)
    if bill.status == "CANCELLED":
        raise HTTPException(status_code=409, detail="This bill is cancelled")
    if not bill.journal_id:
        raise HTTPException(status_code=409, detail="The bill must be approved before it is paid")
    bank = scoped_account(db, scope, data.bank_account_id)
    if not bank.is_bank:
        raise HTTPException(status_code=422, detail="Not a bank account")
    paid = sum((money(p.amount) for p in bill.payments), ZERO)
    due = money(bill.total_amount) - money(bill.tds_amount) - paid
    amount = money(data.amount)
    if amount > due:
        raise HTTPException(status_code=422, detail=f"Only {due} is left to pay on this bill")
    ensure_period_open(db, scope, data.payment_date)
    pay = VendorPayment(tenant_id=scope.tenant_id, company_id=scope.company_id, bill_id=bill.id, amount=amount,
                        payment_date=data.payment_date, payment_method=data.payment_method, reference=data.reference, notes=data.notes)
    db.add(pay)
    db.flush()
    req = BillPostingRequest(tenant_id=scope.tenant_id, company_id=scope.company_id, kind="PAYMENT", vendor_payment_id=pay.id,
                             vendor_bill_id=bill.id, bank_account_id=bank.id, notes=data.notes, created_by=scope.actor)
    db.add(req)
    db.flush()
    audit(db, scope, "PAYMENT_POSTING_REQUESTED", "vendor_bill", bill.id, {"payment_id": pay.id, "amount": amount, "reference": data.reference})
    db.commit()
    return {**ser(req), "amount": amount}


@router.delete("/payments/{payment_id}")
def remove_unposted_payment(payment_id: int, scope: Scope = Depends(require_roles("ACCOUNTS", "FINANCE_REVIEWER")), db: Session = Depends(get_db)):
    """Removes a payment that never reached the books (for example after its approval was refused), so the bill is due again."""
    pay = db.query(VendorPayment).filter(VendorPayment.id == payment_id, VendorPayment.company_id == scope.company_id).with_for_update().first()
    if not pay:
        raise HTTPException(status_code=404, detail="Vendor payment not found")
    if pay.journal_id or _pending_exists(db, BillPostingRequest.vendor_payment_id, pay.id):
        raise HTTPException(status_code=409, detail="This payment is in the books or waiting for approval")
    for r in db.query(BillPostingRequest).filter(BillPostingRequest.vendor_payment_id == pay.id):
        r.vendor_payment_id = None
    audit(db, scope, "VENDOR_PAYMENT_REMOVED", "vendor_bill", pay.bill_id,
          {"payment_id": pay.id, "amount": pay.amount, "payment_date": pay.payment_date, "reference": pay.reference})
    db.flush()
    db.delete(pay)
    db.commit()
    return {"removed": payment_id}


@router.get("/unposted-payments")
def unposted_payments(scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    """Payments recorded against a bill that are neither in the books nor waiting for approval."""
    waiting = db.query(BillPostingRequest.vendor_payment_id).filter(
        BillPostingRequest.company_id == scope.company_id, BillPostingRequest.vendor_payment_id.isnot(None),
        BillPostingRequest.status.in_(["PENDING_APPROVAL", "POSTED"]))
    rows = db.query(VendorPayment, VendorBill).join(VendorBill, VendorBill.id == VendorPayment.bill_id).filter(
        VendorPayment.company_id == scope.company_id, VendorPayment.journal_id.is_(None), ~VendorPayment.id.in_(waiting)).order_by(VendorPayment.id).all()
    return [{"payment_id": p.id, "bill_id": b.id, "bill_number": b.bill_number, "amount": p.amount, "payment_date": p.payment_date,
             "reference": p.reference, "bill_posted": bool(b.journal_id)} for p, b in rows]


@router.get("")
def list_requests(status: Optional[str] = None, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    q = db.query(BillPostingRequest).filter(BillPostingRequest.company_id == scope.company_id)
    if status:
        q = q.filter(BillPostingRequest.status == status)
    return [ser(r) for r in q.order_by(BillPostingRequest.id.desc()).limit(500)]


@router.post("/{request_id}/approve")
def approve(request_id: int, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    req = db.query(BillPostingRequest).filter(BillPostingRequest.id == request_id, BillPostingRequest.company_id == scope.company_id).with_for_update().first()
    if not req or req.status != "PENDING_APPROVAL":
        raise HTTPException(status_code=404, detail="Pending posting request not found")
    bill = db.query(VendorBill).filter(VendorBill.id == req.vendor_bill_id).with_for_update().one()
    party = party_ledger_name(db, scope, "VENDOR", bill.vendor_id)
    payable = account_by_role(db, scope, "PAYABLE")
    if req.kind == "BILL":
        check_approval(db, scope, "VENDOR_BILL", bill.total_amount, req.created_by)
        ensure_period_open(db, scope, bill.bill_date)
        lines = [Line(account_id=req.expense_account_id, debit=money(bill.subtotal), cost_centre=req.cost_centre,
                      memo=(bill.description or "")[:255])]
        for role, amt in (("INPUT_CGST", req.cgst), ("INPUT_SGST", req.sgst), ("INPUT_IGST", req.igst)):
            if amt:
                lines.append(Line(account_id=account_by_role(db, scope, role).id, debit=amt))
        lines.append(Line(account_id=payable.id, credit=money(bill.total_amount) - req.tds_amount, party_type="VENDOR",
                          party_id=bill.vendor_id, party_ledger_name=party, bill_reference=bill.bill_number, bill_type="NEW"))
        if req.tds_amount:
            lines.append(Line(account_id=account_by_role(db, scope, "TDS_PAYABLE").id, credit=req.tds_amount, memo=f"TDS {req.tds_section}"))
        round_off = money(bill.total_amount) - money(bill.subtotal) - money(bill.tax_amount)
        if round_off:
            if abs(round_off) > 1:
                raise HTTPException(status_code=422, detail=f"Bill total differs from subtotal + tax by {round_off}; fix the bill")
            ro = account_by_role(db, scope, "ROUND_OFF").id
            lines.append(Line(account_id=ro, debit=round_off, memo="Round off") if round_off > 0
                         else Line(account_id=ro, credit=-round_off, memo="Round off"))
        entry = build_journal(db, scope, entry_date=bill.bill_date, lines=lines, voucher_type="Purchase", source_type="VENDOR_BILL",
                              source_id=bill.id, source_reference=bill.bill_number, idempotency_key=f"VENDOR_BILL:{bill.id}:{req.id}",  # per request: a reversed bill can be posted again
                             
                              narration=f"Vendor bill {bill.bill_number}", status="APPROVED", approved_by=scope.actor)
        bill.journal_id, bill.tds_amount = entry.id, req.tds_amount
        if req.cgst or req.sgst or req.igst:
            raise_exception(db, scope.tenant_id, scope.company_id, "ITC_2B_MATCH_PENDING",
                            f"Bill {bill.bill_number}: input GST {req.cgst + req.sgst + req.igst} to be matched with GSTR-2B before claiming ITC.",
                            severity="LOW", owner_role="ACCOUNTS", entity_type="vendor_bill", entity_id=bill.id)
    else:
        pay = db.query(VendorPayment).filter(VendorPayment.id == req.vendor_payment_id).one()
        check_approval(db, scope, "VENDOR_PAYMENT", pay.amount, req.created_by)
        ensure_period_open(db, scope, pay.payment_date)
        entry = build_journal(db, scope, entry_date=pay.payment_date, voucher_type="Payment", source_type="VENDOR_PAYMENT",
                              source_id=pay.id, source_reference=pay.reference or bill.bill_number,
                              idempotency_key=f"VENDOR_PAYMENT:{pay.id}", narration=f"Payment for {bill.bill_number} {pay.reference or ''}",
                              status="APPROVED", approved_by=scope.actor,
                              lines=[Line(account_id=payable.id, debit=money(pay.amount), party_type="VENDOR", party_id=bill.vendor_id,
                                          party_ledger_name=party, bill_reference=bill.bill_number, bill_type="AGAINST"),
                                     Line(account_id=req.bank_account_id, credit=money(pay.amount), memo=pay.reference)])
        pay.journal_id = entry.id
        from app.core.models import FinanceException
        for ex in db.query(FinanceException).filter(FinanceException.company_id == scope.company_id, FinanceException.code == "VENDOR_PAYMENT_NOT_POSTED",
                                                    FinanceException.entity_id == str(pay.id), FinanceException.status == "OPEN"):
            ex.status, ex.resolution_note, ex.resolved_by, ex.resolved_at = "RESOLVED", "Payment posted to the books", scope.actor, now()
    req.status, req.approved_by, req.approved_at, req.journal_id = "POSTED", scope.actor, now(), entry.id
    audit(db, scope, f"{req.kind}_POSTED", "bill_posting_request", req.id, {"journal_id": entry.id})
    db.commit()
    return ser(req)


@router.post("/{request_id}/reject")
def reject(request_id: int, scope: Scope = Depends(require_roles("APPROVER", "FINANCE_REVIEWER")), db: Session = Depends(get_db)):
    req = db.query(BillPostingRequest).filter(BillPostingRequest.id == request_id, BillPostingRequest.company_id == scope.company_id).with_for_update().first()
    if not req or req.status != "PENDING_APPROVAL":
        raise HTTPException(status_code=404, detail="Pending posting request not found")
    req.status = "REJECTED"
    audit(db, scope, "POSTING_REJECTED", "bill_posting_request", req.id)
    db.commit()
    return ser(req)
