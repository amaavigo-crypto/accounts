from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session, selectinload

from app.core.audit import audit
from app.core.deps import Scope, get_scope, require_roles
from app.database import get_db
from app.modules.foundation.services import approval_problem, get_company
from app.modules.revenue_ops.services import release_milestones
from app.modules.tax_invoices import pdf, services
from app.modules.tax_invoices.models import CreditNote, TaxInvoice
from app.modules.tax_invoices.schemas import CreditNoteCreate, IrnIn, RejectIn, TaxInvoiceCreate

router = APIRouter(prefix="/api/tax-invoices", tags=["Tax Invoices"])
PREPARERS = ("ACCOUNTS", "SALES", "FINANCE_REVIEWER")


def _get(db, scope, invoice_id, lock=False) -> TaxInvoice:
    q = db.query(TaxInvoice).options(selectinload(TaxInvoice.lines)).filter(
        TaxInvoice.id == invoice_id, TaxInvoice.company_id == scope.company_id)
    if lock:
        q = q.with_for_update()
    inv = q.first()
    if not inv:
        raise HTTPException(status_code=404, detail="Tax invoice not found")
    return inv


def ser(inv: TaxInvoice) -> dict:
    fields = ["id", "client_id", "proforma_id", "billing_event_key", "invoice_number", "invoice_date", "due_date",
              "supply_type", "place_of_supply", "client_name", "client_gstin", "currency", "exchange_rate", "po_reference",
              "notes", "taxable_total", "cgst_total", "sgst_total", "igst_total", "grand_total", "grand_total_base",
              "credited_taxable", "status", "irn_required", "irn", "irn_ack_no", "irn_ack_date", "irn_mode", "journal_id",
              "ar_invoice_id", "created_by", "approved_by", "approved_at", "issued_by", "issued_at", "rejected_reason"]
    out = {f: getattr(inv, f) for f in fields}
    out["lines"] = [{f: getattr(l, f) for f in ["line_no", "service_item_id", "description", "sac", "quantity", "unit_price",
                                                 "discount", "taxable_value", "gst_rate", "cgst", "sgst", "igst", "line_total",
                                                 "revenue_account_id", "cost_centre"]} for l in inv.lines]
    return out


def ser_cn(n: CreditNote) -> dict:
    return {f: getattr(n, f) for f in ["id", "tax_invoice_id", "note_number", "note_date", "reason", "description",
                                        "taxable_value", "cgst", "sgst", "igst", "total", "status", "journal_id",
                                        "created_by", "approved_by", "approved_at"]}


@router.post("", status_code=201)
def create(data: TaxInvoiceCreate, scope: Scope = Depends(require_roles(*PREPARERS)), db: Session = Depends(get_db)):
    inv = services.build_draft(db, scope, data, allow_inactive_client=True)
    db.commit()
    return ser(_get(db, scope, inv.id))


@router.get("")
def list_invoices(status: Optional[str] = None, client_id: Optional[int] = None, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    q = db.query(TaxInvoice).options(selectinload(TaxInvoice.lines)).filter(TaxInvoice.company_id == scope.company_id)
    if status:
        q = q.filter(TaxInvoice.status == status)
    if client_id:
        q = q.filter(TaxInvoice.client_id == client_id)
    return [ser(i) for i in q.order_by(TaxInvoice.id.desc()).limit(500)]


@router.get("/{invoice_id}")
def get_one(invoice_id: int, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    inv = _get(db, scope, invoice_id)
    problem = approval_problem(db, scope, "TAX_INVOICE", inv.grand_total_base, inv.created_by)
    return {**ser(inv), "approval": {"can_approve": problem is None, "reason": problem, "own": inv.created_by == scope.actor}}


@router.put("/{invoice_id}")
def edit_draft(invoice_id: int, data: TaxInvoiceCreate, scope: Scope = Depends(require_roles(*PREPARERS)), db: Session = Depends(get_db)):
    inv = _get(db, scope, invoice_id, lock=True)
    services.update_draft(db, scope, inv, data)
    db.commit()
    return ser(_get(db, scope, invoice_id))


@router.delete("/{invoice_id}")
def delete_draft(invoice_id: int, scope: Scope = Depends(require_roles(*PREPARERS)), db: Session = Depends(get_db)):
    inv = _get(db, scope, invoice_id, lock=True)
    if inv.status != "DRAFT":
        raise HTTPException(status_code=409, detail="Only drafts can be deleted; issued invoices need a credit note")
    release_milestones(db, scope, inv.id)
    audit(db, scope, "TAX_INVOICE_DRAFT_DELETED", "tax_invoice", inv.id)
    db.delete(inv)
    db.commit()
    return {"deleted": invoice_id}


@router.post("/{invoice_id}/submit")
def submit(invoice_id: int, scope: Scope = Depends(require_roles(*PREPARERS)), db: Session = Depends(get_db)):
    inv = _get(db, scope, invoice_id, lock=True)
    services.submit(db, scope, inv)
    db.commit()
    return ser(inv)


@router.post("/{invoice_id}/approve")
def approve(invoice_id: int, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    inv = _get(db, scope, invoice_id, lock=True)
    services.approve(db, scope, inv)
    db.commit()
    return ser(inv)


@router.post("/{invoice_id}/reject")
def reject(invoice_id: int, data: RejectIn, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    inv = _get(db, scope, invoice_id, lock=True)
    services.reject(db, scope, inv, data.reason)
    db.commit()
    return ser(inv)


@router.post("/{invoice_id}/irn")
def record_irn(invoice_id: int, data: IrnIn, scope: Scope = Depends(require_roles("ACCOUNTS", "FINANCE_REVIEWER")), db: Session = Depends(get_db)):
    """Records the IRN returned by the IRP. Direct IRP/GSP API submission plugs in here."""
    inv = _get(db, scope, invoice_id, lock=True)
    if inv.status != "APPROVED":
        raise HTTPException(status_code=409, detail="IRN can be recorded only on an APPROVED, not-yet-issued invoice")
    if inv.irn:
        raise HTTPException(status_code=409, detail="IRN already recorded")
    if db.query(TaxInvoice).filter(TaxInvoice.company_id == scope.company_id, TaxInvoice.irn == data.irn).first():
        raise HTTPException(status_code=409, detail="IRN already used on another invoice")
    inv.irn, inv.irn_ack_no, inv.irn_ack_date, inv.signed_qr, inv.irn_mode = data.irn, data.ack_no, data.ack_date, data.signed_qr, "MANUAL"
    audit(db, scope, "TAX_INVOICE_IRN_RECORDED", "tax_invoice", inv.id, {"irn": data.irn})
    db.commit()
    return ser(inv)


@router.post("/{invoice_id}/issue")
def issue(invoice_id: int, scope: Scope = Depends(require_roles("ACCOUNTS", "FINANCE_REVIEWER", "APPROVER")), db: Session = Depends(get_db)):
    inv = _get(db, scope, invoice_id, lock=True)
    services.issue(db, scope, inv)
    db.commit()
    return ser(_get(db, scope, invoice_id))


@router.get("/{invoice_id}/pdf")
def invoice_pdf(invoice_id: int, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    inv = _get(db, scope, invoice_id)
    if inv.status != "ISSUED":
        raise HTTPException(status_code=409, detail="PDF is available only for issued invoices")
    buf = pdf.render(get_company(db, scope), inv)
    return StreamingResponse(buf, media_type="application/pdf",
                             headers={"Content-Disposition": f'inline; filename="{inv.invoice_number}.pdf"'})


# ---------------- Credit notes ----------------

@router.post("/{invoice_id}/credit-notes", status_code=201)
def create_credit_note(invoice_id: int, data: CreditNoteCreate, scope: Scope = Depends(require_roles("ACCOUNTS", "FINANCE_REVIEWER")), db: Session = Depends(get_db)):
    inv = _get(db, scope, invoice_id, lock=True)
    note = services.draft_credit_note(db, scope, inv, data)
    db.commit()
    return ser_cn(note)


@router.get("/{invoice_id}/credit-notes")
def list_credit_notes(invoice_id: int, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    _get(db, scope, invoice_id)
    return [ser_cn(n) for n in db.query(CreditNote).filter(CreditNote.tax_invoice_id == invoice_id).order_by(CreditNote.id)]


@router.post("/credit-notes/{note_id}/approve")
def approve_credit_note(note_id: int, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    note = db.query(CreditNote).filter(CreditNote.id == note_id, CreditNote.company_id == scope.company_id).with_for_update().first()
    if not note:
        raise HTTPException(status_code=404, detail="Credit note not found")
    services.issue_credit_note(db, scope, note)
    db.commit()
    return ser_cn(note)


@router.post("/credit-notes/{note_id}/reject")
def reject_credit_note(note_id: int, data: RejectIn, scope: Scope = Depends(require_roles("APPROVER", "FINANCE_REVIEWER")), db: Session = Depends(get_db)):
    note = db.query(CreditNote).filter(CreditNote.id == note_id, CreditNote.company_id == scope.company_id).with_for_update().first()
    if not note or note.status != "PENDING_APPROVAL":
        raise HTTPException(status_code=404, detail="Pending credit note not found")
    note.status = "REJECTED"
    audit(db, scope, "CREDIT_NOTE_REJECTED", "credit_note", note.id, {"reason": data.reason})
    db.commit()
    return ser_cn(note)
