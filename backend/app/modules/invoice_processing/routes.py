"""Vendor invoice inbox: upload (many at once) -> rule/OCR extraction (no AI) ->
person reviews the pre-filled bill form -> save creates the vendor bill."""
import hashlib
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.deps import Scope, get_scope
from app.database import get_db
from app.modules.accounts_payable.models import VendorBill
from app.modules.invoice_processing import pipeline
from app.modules.invoice_processing.masking import can_see_unmasked
from app.modules.invoice_processing.models import InvoiceDocument, InvoiceVendorTemplate
from app.modules.invoice_processing.ocr import IMAGE_TYPES, MAX_PAGES, ExtractionError, count_pages, render_page_png, sniff_type, tesseract_available
from app.modules.invoice_processing.templates import TEMPLATE_FIELDS, learn_zones, read_zone
from app.modules.vendor_management.models import Vendor

router = APIRouter(prefix="/api/invoice-processing", tags=["Invoice Processing"])

MAX_FILE_SIZE = 25 * 1024 * 1024
MAX_FILES_PER_UPLOAD = 25
ALLOWED_EXT = {".pdf": "application/pdf", **IMAGE_TYPES}
PREPARER_ROLES = ("ACCOUNTS", "FINANCE_REVIEWER", "APPROVER")


def _doc(db, scope, doc_id) -> InvoiceDocument:
    d = db.query(InvoiceDocument).filter(InvoiceDocument.id == doc_id, InvoiceDocument.company_id == scope.company_id).first()
    if not d:
        raise HTTPException(404, "Invoice not found")
    return d


def _fv(d, key):
    return ((d.extracted_fields or {}).get(key) or {}).get("value")


def summary(d: InvoiceDocument) -> dict:
    v = d.validation_results or {}
    return {
        "id": d.id, "original_filename": d.original_filename, "content_type": d.content_type, "file_size": d.file_size,
        "page_count": d.page_count, "extraction_method": d.extraction_method, "ocr_page_count": d.ocr_page_count,
        "automation_status": d.automation_status, "automation_error": d.automation_error,
        "extraction_note": d.extraction_error, "validation_status": d.validation_status,
        "issue_count": len(v.get("issues") or []), "warning_count": len(v.get("warnings") or []),
        "vendor_match_status": d.vendor_match_status, "matched_vendor_id": d.matched_vendor_id,
        "vendor_name": _fv(d, "vendor_name"), "invoice_number": _fv(d, "invoice_number"),
        "invoice_date": _fv(d, "invoice_date"), "grand_total": _fv(d, "grand_total"),
        "review_status": d.review_status, "vendor_bill_id": d.approved_vendor_bill_id,
        "uploaded_by": d.uploaded_by, "uploaded_at": d.uploaded_at, "processed_at": d.processed_at,
    }


# ---------------------------------------------------------------- upload

@router.post("/upload")
async def upload(files: list[UploadFile] = File(...), scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    """Upload one or many invoices. Each file is accepted or rejected on its own."""
    scope.require(*PREPARER_ROLES)
    if len(files) > MAX_FILES_PER_UPLOAD:
        raise HTTPException(400, f"Upload at most {MAX_FILES_PER_UPLOAD} files at a time")
    accepted, rejected, seen = [], [], set()
    for f in files:
        name = (f.filename or "").replace("\\", "/").split("/")[-1][:255] or "invoice"
        try:
            ext = Path(name).suffix.lower()
            if ext not in ALLOWED_EXT:
                raise ValueError("Only PDF, PNG, JPG or TIFF files are accepted")
            content = await f.read(MAX_FILE_SIZE + 1)
            if not content:
                raise ValueError("File is empty")
            if len(content) > MAX_FILE_SIZE:
                raise ValueError(f"File is larger than {MAX_FILE_SIZE // (1024 * 1024)} MB")
            ctype = sniff_type(content)
            if ctype is None or ctype != ALLOWED_EXT[ext]:
                raise ValueError("File content does not match its extension")
            pages = count_pages(content, ctype)
            if pages > MAX_PAGES:
                raise ValueError(f"{pages} pages: the limit is {MAX_PAGES}. Split the file.")
            digest = hashlib.sha256(content).hexdigest()
            if digest in seen:
                raise ValueError("Same file selected twice in this upload")
            existing = db.query(InvoiceDocument).filter(InvoiceDocument.company_id == scope.company_id,
                                                        InvoiceDocument.file_hash == digest,
                                                        InvoiceDocument.review_status != "DISCARDED").first()
            if existing:
                rejected.append({"filename": name, "reason": f"Already uploaded as #{existing.id}", "existing_id": existing.id})
                continue
            seen.add(digest)
            key = f"{scope.tenant_id}/{scope.company_id}/{uuid4().hex}{ext}"
            path = pipeline.file_path(key)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
            doc = InvoiceDocument(tenant_id=scope.tenant_id, company_id=scope.company_id, original_filename=name,
                                  storage_key=key, content_type=ctype, file_size=len(content), file_hash=digest,
                                  page_count=pages, uploaded_by=scope.actor, automation_status="QUEUED",
                                  processing_status="UPLOADED", review_status="PENDING")
            db.add(doc)
            db.commit()
            db.refresh(doc)
            accepted.append(doc)
        except (ValueError, ExtractionError) as e:
            rejected.append({"filename": name, "reason": str(e)})
        finally:
            await f.close()
    if accepted:
        audit(db, scope, "INVOICES_UPLOADED", "invoice_document", None, {"ids": [d.id for d in accepted]})
        db.commit()
    for d in accepted:
        pipeline.enqueue(d.id)
    for d in accepted:
        db.refresh(d)
    return {"accepted": [summary(d) for d in accepted], "rejected": rejected,
            "ocr_available": tesseract_available()}


# ---------------------------------------------------------------- read

@router.get("/")
def list_documents(status: Optional[str] = None, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    q = db.query(InvoiceDocument).filter(InvoiceDocument.company_id == scope.company_id)
    if status:
        q = q.filter(InvoiceDocument.review_status == status.upper())
    return [summary(d) for d in q.order_by(InvoiceDocument.id.desc()).limit(500)]


@router.get("/ocr-status")
def ocr_status(scope: Scope = Depends(get_scope)):
    return {"tesseract_available": tesseract_available()}


@router.get("/{doc_id}")
def get_document(doc_id: int, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    d = _doc(db, scope, doc_id)
    tpl = db.get(InvoiceVendorTemplate, d.template_id) if d.template_id else None
    return {
        **summary(d),
        "fields": d.extracted_fields or {},
        "validation": d.validation_results or {},
        "vendor_match_message": d.vendor_match_message,
        "pages": [{"n": p["n"], "method": p["method"], "note": p.get("note")} for p in (d.page_words or [])],
        "masked": not can_see_unmasked(scope),
        "sensitive_count": len(d.sensitive_boxes or []),
        "template": {"id": tpl.id, "fields": sorted((tpl.zones or {}).keys()), "times_used": tpl.times_used} if tpl else None,
        "reviewed_data": d.reviewed_data, "reviewed_by": d.reviewed_by, "discard_reason": d.discard_reason,
    }


@router.get("/{doc_id}/file")
def get_file(doc_id: int, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    if not can_see_unmasked(scope):
        raise HTTPException(403, "Original file is restricted to finance roles; use the page preview")
    d = _doc(db, scope, doc_id)
    path = pipeline.file_path(d.storage_key)
    if not path.is_file():
        raise HTTPException(404, "File missing on server")
    return FileResponse(path, media_type=d.content_type, filename=d.original_filename)


@router.get("/{doc_id}/pages/{page_no}/image")
def page_image(doc_id: int, page_no: int, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    d = _doc(db, scope, doc_id)
    path = pipeline.file_path(d.storage_key)
    if not path.is_file():
        raise HTTPException(404, "File missing on server")
    boxes = None
    if not can_see_unmasked(scope):
        boxes = [s["box"] for s in (d.sensitive_boxes or []) if s["page"] == page_no]
    try:
        png = render_page_png(path.read_bytes(), d.content_type, page_no, boxes)
    except ExtractionError as e:
        raise HTTPException(404, str(e))
    return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=300"})


@router.get("/{doc_id}/text")
def get_text(doc_id: int, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    d = _doc(db, scope, doc_id)
    return {"id": d.id, "text": d.extracted_text or "", "masked": True}


# ---------------------------------------------------------------- actions

@router.post("/{doc_id}/reprocess")
def reprocess(doc_id: int, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    scope.require(*PREPARER_ROLES)
    d = _doc(db, scope, doc_id)
    if d.review_status != "PENDING":
        raise HTTPException(409, f"Invoice is {d.review_status}")
    if d.automation_status == "PROCESSING":
        raise HTTPException(409, "Already processing")
    d.automation_status, d.automation_error = "QUEUED", None
    db.commit()
    pipeline.enqueue(d.id)
    db.refresh(d)
    return summary(d)


class ZoneIn(BaseModel):
    field: str
    page: int = Field(ge=1)
    box: list[float] = Field(min_length=4, max_length=4)


@router.post("/{doc_id}/zone-read")
def zone_read(doc_id: int, data: ZoneIn, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    """User drew a box on the page: read just that area for one field."""
    scope.require(*PREPARER_ROLES)
    if data.field not in TEMPLATE_FIELDS:
        raise HTTPException(422, "Unknown field")
    d = _doc(db, scope, doc_id)
    x0, y0, x1, y1 = data.box
    box = [max(0, min(x0, x1)), max(0, min(y0, y1)), min(1, max(x0, x1)), min(1, max(y0, y1))]
    value, raw = read_zone(d.page_words or [], data.page, box, data.field)
    n = len(d.page_words or [])
    ref = "first" if data.page == 1 else "last" if data.page == n else data.page
    return {"field": data.field, "value": None if value is None else str(value), "text": raw, "zone": {"page": ref, "box": box}}


class BillFromInvoice(BaseModel):
    vendor_id: int
    bill_number: str = Field(min_length=1, max_length=100)
    bill_date: date
    due_date: date
    description: Optional[str] = None
    subtotal: Decimal = Field(gt=0)
    cgst_amount: Decimal = Field(default=Decimal("0"), ge=0)
    sgst_amount: Decimal = Field(default=Decimal("0"), ge=0)
    igst_amount: Decimal = Field(default=Decimal("0"), ge=0)
    cess_amount: Decimal = Field(default=Decimal("0"), ge=0)
    round_off: Decimal = Field(default=Decimal("0"), ge=Decimal("-1"), le=Decimal("1"))
    currency: str = "INR"
    zones: dict = Field(default_factory=dict)     # boxes the user drew: {field: {page, box}}


@router.post("/{doc_id}/create-bill", status_code=201)
def create_bill(doc_id: int, data: BillFromInvoice, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    """Save the reviewed form as a vendor bill. Posting to the books is a separate,
    maker-checker step in Bills → Books."""
    scope.require(*PREPARER_ROLES)
    d = db.query(InvoiceDocument).filter(InvoiceDocument.id == doc_id, InvoiceDocument.company_id == scope.company_id).with_for_update().first()
    if not d:
        raise HTTPException(404, "Invoice not found")
    if d.review_status == "BILL_CREATED":
        raise HTTPException(409, f"Bill already created (#{d.approved_vendor_bill_id})")
    if d.review_status == "DISCARDED":
        raise HTTPException(409, "Invoice was discarded")
    if d.automation_status in ("QUEUED", "PROCESSING"):
        raise HTTPException(409, "Still reading this invoice; wait a moment")
    vendor = db.query(Vendor).filter(Vendor.id == data.vendor_id, Vendor.company_id == scope.company_id).first()
    if not vendor:
        raise HTTPException(422, "Select a valid vendor")
    if data.due_date < data.bill_date:
        raise HTTPException(422, "Due date cannot be before bill date")
    if data.bill_date > date.today():
        raise HTTPException(422, "Bill date is in the future")
    if data.igst_amount and (data.cgst_amount or data.sgst_amount):
        raise HTTPException(422, "Use either IGST or CGST+SGST, not both")
    if data.cgst_amount != data.sgst_amount:
        raise HTTPException(422, "CGST and SGST must be equal")
    currency = data.currency.upper().strip()
    if len(currency) != 3:
        raise HTTPException(422, "Currency must be a 3-letter code")
    bill_no = data.bill_number.strip()
    if db.query(VendorBill).filter(VendorBill.company_id == scope.company_id, VendorBill.vendor_id == vendor.id,
                                   VendorBill.bill_number == bill_no).first():
        raise HTTPException(409, f"Bill {bill_no} already exists for {vendor.name}")

    tax = data.cgst_amount + data.sgst_amount + data.igst_amount + data.cess_amount
    total = data.subtotal + tax + data.round_off
    bill = VendorBill(tenant_id=scope.tenant_id, company_id=scope.company_id, vendor_id=vendor.id, bill_number=bill_no,
                      bill_date=data.bill_date, due_date=data.due_date,
                      description=(data.description or "").strip() or f"Invoice {bill_no} ({d.original_filename})",
                      subtotal=data.subtotal, tax_amount=tax, total_amount=total, currency=currency, status="APPROVED")
    db.add(bill)
    db.flush()

    reviewed = data.model_dump(mode="json", exclude={"zones"})
    extracted = d.extracted_fields or {}
    def _same(a, b):
        if a in (None, ""):
            return True                      # nothing was extracted: user typed it, not a correction
        try:
            return Decimal(str(a)) == Decimal(str(b))
        except Exception:
            return str(a).strip() == str(b).strip()
    corrected = sorted(k for k, k2 in [("bill_number", "invoice_number"), ("bill_date", "invoice_date"), ("due_date", "due_date"),
                                        ("subtotal", "taxable_amount"), ("cgst_amount", "cgst_amount"), ("sgst_amount", "sgst_amount"),
                                        ("igst_amount", "igst_amount")]
                       if not _same((extracted.get(k2) or {}).get("value"), reviewed[k]))
    d.reviewed_data = {**reviewed, "corrected_fields": corrected}
    d.reviewed_by, d.reviewed_at = scope.actor, datetime.utcnow()
    d.review_status, d.approved_by, d.approved_at, d.approved_vendor_bill_id = "BILL_CREATED", scope.actor, datetime.utcnow(), bill.id
    d.matched_vendor_id, d.vendor_match_status = vendor.id, "MATCHED"

    # learn this vendor's layout for next time (zone template)
    if d.page_words:
        tpl = db.query(InvoiceVendorTemplate).filter(InvoiceVendorTemplate.company_id == scope.company_id,
                                                     InvoiceVendorTemplate.vendor_id == vendor.id).first()
        confirmed = {"invoice_number": bill_no, "invoice_date": data.bill_date, "taxable_amount": data.subtotal,
                     "cgst_amount": data.cgst_amount, "sgst_amount": data.sgst_amount, "igst_amount": data.igst_amount,
                     "grand_total": total}
        zones = learn_zones(d.page_words, confirmed, tpl.zones if tpl else {}, data.zones)
        if zones:
            if not tpl:
                tpl = InvoiceVendorTemplate(tenant_id=scope.tenant_id, company_id=scope.company_id, vendor_id=vendor.id, zones={})
                db.add(tpl)
            tpl.zones, tpl.updated_by = zones, scope.actor
    audit(db, scope, "VENDOR_BILL_FROM_INVOICE", "vendor_bill", bill.id,
          {"invoice_document_id": d.id, "corrected_fields": corrected, "total": str(total)})
    db.commit()
    return {"bill_id": bill.id, "bill_number": bill.bill_number, "total_amount": str(bill.total_amount),
            "corrected_fields": corrected, "invoice": summary(d)}


class DiscardIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


@router.post("/{doc_id}/discard")
def discard(doc_id: int, data: DiscardIn, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    scope.require(*PREPARER_ROLES)
    d = _doc(db, scope, doc_id)
    if d.review_status == "BILL_CREATED":
        raise HTTPException(409, "A bill was already created from this invoice; cancel the bill instead")
    d.review_status, d.discard_reason = "DISCARDED", data.reason
    audit(db, scope, "INVOICE_DISCARDED", "invoice_document", d.id, {"reason": data.reason})
    db.commit()
    return summary(d)


@router.delete("/templates/{vendor_id}")
def reset_template(vendor_id: int, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    """Forget a vendor's learned layout (e.g. vendor changed their invoice design)."""
    scope.require("FINANCE_REVIEWER", "ACCOUNTS")
    tpl = db.query(InvoiceVendorTemplate).filter(InvoiceVendorTemplate.company_id == scope.company_id,
                                                 InvoiceVendorTemplate.vendor_id == vendor_id).first()
    if tpl:
        db.query(InvoiceDocument).filter(InvoiceDocument.template_id == tpl.id).update({"template_id": None})
        db.delete(tpl)
        audit(db, scope, "INVOICE_TEMPLATE_RESET", "vendor", vendor_id)
        db.commit()
    return {"ok": True}
