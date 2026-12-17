"""Keeps source documents in step when their journal is reversed.

Only sources handled here can be reversed from the ledger. Tax invoices, receipts, credit notes and
foreign remittances are blocked: reversing only the journal would leave the receivable wrong.
"""
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.deps import Scope
from app.core.money import ZERO
from app.modules.accounts_payable.models import VendorBill, VendorPayment
from app.modules.accounts_receivable.models import ARInvoice
from app.modules.ledger.models import JournalEntry
from app.modules.payables_posting.models import BillPostingRequest
from app.modules.receipts.models import AdvanceApplication, Receipt

REVERSIBLE = {"MANUAL", "OPENING", "VENDOR_BILL", "VENDOR_PAYMENT", "ADVANCE_APPLICATION",
              "TDS_CHALLAN", "GST_PAYMENT", "PAYROLL", "PAYROLL_PAYMENT", "STATUTORY_PAYMENT"}


def check_reversible(entry: JournalEntry):
    if entry.source_type not in REVERSIBLE:
        raise HTTPException(status_code=409, detail=f"A {entry.source_type} journal cannot be reversed directly: the source document "
                                                    "(invoice, receipt or remittance) would no longer match the books")


def undo_source(db: Session, scope: Scope, entry: JournalEntry):
    """Call after reverse_journal, in the same transaction."""
    if entry.source_type == "VENDOR_BILL":
        _undo_bill(db, scope, entry)
    elif entry.source_type == "VENDOR_PAYMENT":
        _undo_payment(db, scope, entry)
    elif entry.source_type == "ADVANCE_APPLICATION":
        _undo_advance(db, scope, entry)
    elif entry.source_type == "TDS_CHALLAN":
        from app.modules.tds.models import TdsChallan
        c = db.query(TdsChallan).filter(TdsChallan.id == entry.source_id, TdsChallan.company_id == scope.company_id).with_for_update().first()
        if c and c.journal_id == entry.id:
            c.journal_id = None     # the challan can be posted again
            audit(db, scope, "TDS_CHALLAN_UNPOSTED", "tds_challan", c.id, {"journal_id": entry.id})


def _request_for(db, entry) -> BillPostingRequest | None:
    return db.query(BillPostingRequest).filter(BillPostingRequest.company_id == entry.company_id,
                                               BillPostingRequest.journal_id == entry.id).with_for_update().first()


def _undo_bill(db, scope, entry):
    """The bill goes back to 'not posted': it can be corrected, cancelled or posted again."""
    bill = db.query(VendorBill).filter(VendorBill.id == entry.source_id, VendorBill.company_id == scope.company_id).with_for_update().one()
    payments = db.query(BillPostingRequest).filter(BillPostingRequest.vendor_bill_id == bill.id, BillPostingRequest.kind == "PAYMENT",
                                                   BillPostingRequest.status.in_(["PENDING_APPROVAL", "POSTED"])).count()
    if payments:
        raise HTTPException(status_code=409, detail="This bill has posted or pending payments. Reverse or reject those first.")
    bill.journal_id, bill.tds_amount = None, ZERO
    req = _request_for(db, entry)
    if req:
        req.status = "REVERSED"
    audit(db, scope, "VENDOR_BILL_UNPOSTED", "vendor_bill", bill.id, {"journal_id": entry.id})


def _undo_payment(db, scope, entry):
    """The payment is removed so the bill is outstanding again. Journal, reversal and audit log keep the history."""
    db.query(VendorBill).filter(VendorBill.id == db.query(VendorPayment.bill_id).filter(VendorPayment.id == entry.source_id).scalar_subquery()) \
        .with_for_update().one()
    pay = db.query(VendorPayment).filter(VendorPayment.id == entry.source_id, VendorPayment.company_id == scope.company_id).one()
    req = _request_for(db, entry)
    if req:
        req.status, req.vendor_payment_id = "REVERSED", None
    audit(db, scope, "VENDOR_PAYMENT_REVERSED", "vendor_payment", pay.id,
          {"journal_id": entry.id, "bill_id": pay.bill_id, "amount": pay.amount, "payment_date": pay.payment_date,
           "payment_method": pay.payment_method, "reference": pay.reference, "notes": pay.notes})
    db.flush()
    db.delete(pay)


def _undo_advance(db, scope, entry):
    """The advance is available again and the invoice is outstanding again."""
    app_row = db.query(AdvanceApplication).filter(AdvanceApplication.id == entry.source_id,
                                                  AdvanceApplication.company_id == scope.company_id).one()
    r = db.query(Receipt).filter(Receipt.id == app_row.receipt_id).with_for_update().one()
    ar = db.query(ARInvoice).filter(ARInvoice.id == app_row.ar_invoice_id).with_for_update().one()
    amount = Decimal(app_row.amount)
    r.advance_applied = Decimal(r.advance_applied) - amount
    ar.amount_received = Decimal(ar.amount_received) - amount
    ar.outstanding_amount = Decimal(ar.outstanding_amount) + amount
    if ar.status == "PAID":
        ar.status = "OPEN"
    audit(db, scope, "ADVANCE_APPLICATION_REVERSED", "receipt", r.id, {"journal_id": entry.id, "invoice": ar.invoice_number, "amount": amount})
