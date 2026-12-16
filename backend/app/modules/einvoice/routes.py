from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, selectinload

from app.core.audit import audit
from app.core.config import settings
from app.core.deps import Scope, get_scope, require_roles
from app.database import get_db
from app.modules.client_management.models import Client
from app.modules.einvoice.models import EInvoiceAttempt
from app.modules.einvoice.payload import build_payload, fy_of
from app.modules.einvoice.provider import IrpError, get_provider
from app.modules.foundation.services import ensure_period_open, get_company, next_number, now
from app.modules.tax_invoices.models import TaxInvoice

router = APIRouter(prefix="/api/einvoice", tags=["E-invoice (IRP)"])
ROLES = ("ACCOUNTS", "FINANCE_REVIEWER")


class CancelIn(BaseModel):
    reason_code: str = Field(pattern="^[1-4]$")      # 1 duplicate, 2 data-entry mistake, 3 order cancelled, 4 other
    remark: str = Field(min_length=3, max_length=100)


def _inv(db, scope, iid, lock=False) -> TaxInvoice:
    q = db.query(TaxInvoice).options(selectinload(TaxInvoice.lines)).filter(TaxInvoice.id == iid, TaxInvoice.company_id == scope.company_id)
    if lock:
        q = q.with_for_update()
    inv = q.first()
    if not inv:
        raise HTTPException(status_code=404, detail="Tax invoice not found")
    return inv


def _log(db, scope, inv, action, mode, status, code=None, msg=None, response=None):
    db.add(EInvoiceAttempt(tenant_id=scope.tenant_id, company_id=scope.company_id, tax_invoice_id=inv.id, action=action, mode=mode,
                           status=status, error_code=code, error_message=msg, response=response, created_by=scope.actor))


def _adopt(inv: TaxInvoice, res: dict, mode: str):
    inv.irn, inv.irn_ack_no, inv.signed_qr, inv.irn_mode = res["Irn"], str(res.get("AckNo") or ""), res.get("SignedQRCode"), "MOCK" if mode == "MOCK" else "IRP"
    try:
        inv.irn_ack_date = datetime.strptime(str(res.get("AckDt")), "%Y-%m-%d %H:%M:%S")
    except ValueError:
        inv.irn_ack_date = now()


def _doc(inv):
    return "INV", inv.invoice_number


@router.get("/status")
def status(scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    co = get_company(db, scope)
    live_ready = bool(settings.IRP_BASE_URL and settings.IRP_CLIENT_ID and settings.IRP_USERNAME)
    return {"mode": settings.IRP_MODE, "applicable": bool(co.einvoice_applicable),
            "configured": settings.IRP_MODE == "MOCK" or (settings.IRP_MODE == "LIVE" and live_ready),
            "note": {"OFF": "Direct submission is off: record the IRN by hand.",
                     "MOCK": "MOCK mode: IRNs are NOT registered with the government. Development only.",
                     "LIVE": "LIVE: invoices are submitted to the IRP through your GSP."}.get(settings.IRP_MODE, "")}


@router.get("/{iid}/payload")
def preview(iid: int, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    """The exact JSON that would be sent, plus anything the IRP would reject. An unissued invoice has no number yet,
    so a number is shown only once it is reserved (first generate)."""
    inv = _inv(db, scope, iid)
    co = get_company(db, scope)
    client = db.query(Client).filter(Client.id == inv.client_id).first()
    payload, problems = build_payload(co, client, inv)
    return {"payload": payload, "problems": problems}


@router.get("/{iid}/attempts")
def attempts(iid: int, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    _inv(db, scope, iid)
    rows = db.query(EInvoiceAttempt).filter(EInvoiceAttempt.tax_invoice_id == iid).order_by(EInvoiceAttempt.id.desc()).all()
    return [{"id": a.id, "action": a.action, "mode": a.mode, "status": a.status, "error_code": a.error_code, "error_message": a.error_message,
             "created_by": a.created_by, "created_at": a.created_at} for a in rows]


@router.post("/{iid}/generate")
def generate(iid: int, scope: Scope = Depends(require_roles(*ROLES)), db: Session = Depends(get_db)):
    inv = _inv(db, scope, iid, lock=True)
    co = get_company(db, scope)
    if inv.status != "APPROVED":
        raise HTTPException(status_code=409, detail="E-invoice can be generated only for an APPROVED, not-yet-issued invoice")
    if inv.irn:
        raise HTTPException(status_code=409, detail="This invoice already has an IRN")
    if inv.irn_required != "YES":
        raise HTTPException(status_code=422, detail="E-invoicing does not apply to this invoice")
    try:
        provider = get_provider()
    except IrpError as e:
        raise HTTPException(status_code=422, detail=e.message)
    if not inv.invoice_number:                       # the IRP needs the number first; issue() keeps it
        ensure_period_open(db, scope, inv.invoice_date)
        inv.invoice_number = next_number(db, scope, "TAX_INVOICE", inv.invoice_date)
    client = db.query(Client).filter(Client.id == inv.client_id).first()
    payload, problems = build_payload(co, client, inv)
    if problems:
        db.commit()   # keep the reserved number
        raise HTTPException(status_code=422, detail="Fix before sending to the IRP: " + "; ".join(problems))
    fy = fy_of(inv.invoice_date)
    typ, no = _doc(inv)
    try:
        # A previous timeout may have registered the invoice: ask the IRP first instead of sending it twice.
        last = db.query(EInvoiceAttempt).filter(EInvoiceAttempt.tax_invoice_id == inv.id, EInvoiceAttempt.action == "GENERATE").order_by(EInvoiceAttempt.id.desc()).first()
        found = provider.lookup(co.gstin.upper(), fy, typ, no) if last and last.status == "UNCERTAIN" else None
        res = found or provider.generate(payload, fy)
    except IrpError as e:
        if e.code == "2150" and e.data.get("Irn"):            # duplicate: the IRP already holds it; adopt that IRN
            res = e.data
        else:
            _log(db, scope, inv, "GENERATE", provider.mode, "UNCERTAIN" if e.uncertain else "FAILED", e.code, e.message)
            audit(db, scope, "EINVOICE_FAILED", "tax_invoice", inv.id, {"code": e.code, "message": e.message})
            db.commit()
            raise HTTPException(status_code=502 if e.uncertain else 422,
                                detail=(f"IRP did not answer ({e.message}). The invoice may or may not be registered: press Generate again and the system will check with the IRP first."
                                        if e.uncertain else f"IRP rejected the invoice: {e.code} {e.message}"))
    if db.query(TaxInvoice).filter(TaxInvoice.company_id == scope.company_id, TaxInvoice.irn == res["Irn"], TaxInvoice.id != inv.id).first():
        raise HTTPException(status_code=409, detail="This IRN is already used on another invoice")
    _adopt(inv, res, provider.mode)
    _log(db, scope, inv, "GENERATE", provider.mode, "OK", response={"Irn": inv.irn, "AckNo": inv.irn_ack_no})
    audit(db, scope, "EINVOICE_GENERATED", "tax_invoice", inv.id, {"irn": inv.irn, "mode": provider.mode})
    db.commit()
    return {"irn": inv.irn, "ack_no": inv.irn_ack_no, "ack_date": inv.irn_ack_date, "mode": inv.irn_mode, "invoice_number": inv.invoice_number}


@router.post("/{iid}/cancel")
def cancel(iid: int, data: CancelIn, scope: Scope = Depends(require_roles("FINANCE_REVIEWER", "APPROVER")), db: Session = Depends(get_db)):
    """Cancels an IRN within 24 hours, for an invoice that was NOT issued yet. A cancelled IRN's number can never be reused,
    so the invoice is cancelled with it: prepare a fresh invoice. An issued invoice is corrected with a credit note instead."""
    inv = _inv(db, scope, iid, lock=True)
    if inv.status != "APPROVED" or not inv.irn:
        raise HTTPException(status_code=409, detail="Only an APPROVED, not-yet-issued invoice with an IRN can be cancelled this way. Use a credit note for an issued invoice.")
    if inv.irn_mode == "MANUAL":
        raise HTTPException(status_code=422, detail="This IRN was recorded by hand: cancel it on the IRP portal, then cancel the invoice here")
    try:
        provider = get_provider()
        provider.cancel(inv.irn, data.reason_code, data.remark)
    except IrpError as e:
        _log(db, scope, inv, "CANCEL", settings.IRP_MODE, "UNCERTAIN" if e.uncertain else "FAILED", e.code, e.message)
        db.commit()
        raise HTTPException(status_code=502 if e.uncertain else 422, detail=f"IRP: {e.code} {e.message}")
    _log(db, scope, inv, "CANCEL", provider.mode, "OK", response={"irn": inv.irn})
    audit(db, scope, "EINVOICE_CANCELLED", "tax_invoice", inv.id, {"irn": inv.irn, "reason": data.reason_code, "remark": data.remark})
    inv.status, inv.rejected_reason = "CANCELLED", f"IRN cancelled ({data.reason_code}): {data.remark}"
    db.commit()
    return {"status": inv.status, "cancelled_irn": inv.irn}
