"""Background processing queue for uploaded invoices (no AI).

QUEUED -> PROCESSING -> READY | FAILED. Jobs run on a small thread pool so a batch of
long scanned invoices cannot starve the API. Claiming uses a conditional UPDATE, so two
workers never process the same document. Stuck jobs are re-queued at API start-up.
"""
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import update

from app.database import SessionLocal
from app.modules.accounts_payable.models import VendorBill
from app.modules.invoice_processing import fields as F
from app.modules.invoice_processing.masking import find_sensitive, masked_text
from app.modules.invoice_processing.models import InvoiceDocument, InvoiceVendorTemplate
from app.modules.invoice_processing.ocr import ExtractionError, extract_pages
from app.modules.invoice_processing.templates import apply_template
from app.modules.vendor_management.models import Vendor
from app.shared.models import Company

log = logging.getLogger("invoice_pipeline")
UPLOAD_ROOT = Path(__file__).resolve().parents[3] / "uploads" / "invoices"
WORKERS = int(os.getenv("INVOICE_OCR_WORKERS", "2"))
STALE_AFTER = timedelta(minutes=20)
_executor = ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="invoice-ocr")


def file_path(storage_key: str) -> Path:
    root = UPLOAD_ROOT.resolve()
    p = (root / storage_key).resolve()
    if not p.is_relative_to(root):
        raise ValueError("Invalid storage path")
    return p


def enqueue(doc_id: int):
    if os.getenv("INVOICE_PROCESS_INLINE") == "1":
        process_document(doc_id)
    else:
        _executor.submit(_safe_process, doc_id)


def _safe_process(doc_id):
    try:
        process_document(doc_id)
    except Exception:          # never kill the worker thread
        log.exception("invoice %s processing crashed", doc_id)


def _claim(db, doc_id) -> bool:
    res = db.execute(update(InvoiceDocument)
                     .where(InvoiceDocument.id == doc_id, InvoiceDocument.automation_status == "QUEUED")
                     .values(automation_status="PROCESSING", processing_started_at=datetime.utcnow(), automation_error=None))
    db.commit()
    return res.rowcount == 1


def run_extraction(db, doc: InvoiceDocument, content: bytes) -> None:
    pages = [p.as_json() for p in extract_pages(content, doc.content_type)]
    doc.page_count = doc.page_count or len(pages)
    hits = find_sensitive(pages)
    doc.page_words = pages
    doc.sensitive_boxes = [{"page": h["page"], "box": h["box"], "kind": h["kind"]} for h in hits]
    doc.extracted_text = masked_text(pages, hits)
    doc.extraction_method = _method(pages)
    doc.ocr_page_count = sum(1 for p in pages if p["method"] == "OCR")
    doc.extracted_at = datetime.utcnow()
    doc.processing_status = "EXTRACTED"
    notes = [f"Page {p['n']}: {p['note']}" for p in pages if p.get("note")]
    doc.extraction_error = "; ".join(notes) or None
    parse_document(db, doc)


def _method(pages):
    kinds = {p["method"] for p in pages if p["method"] != "NONE"}
    if not kinds:
        return "NONE"
    return kinds.pop() if len(kinds) == 1 else "MIXED"


def parse_document(db, doc: InvoiceDocument) -> None:
    pages = doc.page_words or []
    company = db.get(Company, doc.company_id)
    vendors = db.query(Vendor).filter(Vendor.company_id == doc.company_id).all()

    # pass 1: rules -> vendor; pass 2: re-run with that vendor's zone template, if any
    result = F.extract_fields(pages, company_gstin=company.gstin if company else None,
                              company_state=company.state_code if company else None, vendors=vendors)
    vendor_id = result["fields"]["vendor_id"]["value"]
    tpl = None
    if vendor_id:
        tpl = db.query(InvoiceVendorTemplate).filter(InvoiceVendorTemplate.company_id == doc.company_id,
                                                     InvoiceVendorTemplate.vendor_id == vendor_id).first()
        if tpl and tpl.zones:
            values = apply_template(pages, tpl.zones)
            result = F.extract_fields(pages, company_gstin=company.gstin if company else None,
                                      company_state=company.state_code if company else None, vendors=vendors,
                                      template_values=values)
            tpl.times_used = (tpl.times_used or 0) + 1
    doc.template_id = tpl.id if tpl else None

    fields, issues, warnings, checks = result["fields"], result["issues"], result["warnings"], result["checks"]
    if all(p["method"] == "NONE" for p in pages):
        issues.insert(0, {"code": "NO_TEXT", "message": "No readable text in this file. Enter the bill details by hand."})

    # vendor match
    doc.vendor_matched_at = datetime.utcnow()
    if vendor_id:
        doc.matched_vendor_id, doc.vendor_match_status, doc.vendor_match_method = vendor_id, "MATCHED", "GSTIN_EXACT"
        doc.vendor_match_message = f"Matched by GSTIN: {fields['vendor_name']['value']}"
    else:
        name = (fields["vendor_name"]["value"] or "").strip().casefold()
        by_name = [v for v in vendors if name and " ".join(v.name.casefold().split()) == " ".join(name.split())]
        if len(by_name) == 1:
            v = by_name[0]
            doc.matched_vendor_id, doc.vendor_match_status, doc.vendor_match_method = v.id, "MATCHED", "NAME_EXACT"
            doc.vendor_match_message = f"Matched by name: {v.name} (no GSTIN match): confirm"
            fields["vendor_id"] = F._f(v.id, "medium", "name match")
        else:
            doc.matched_vendor_id, doc.vendor_match_status, doc.vendor_match_method = None, "NOT_MATCHED", None
            doc.vendor_match_message = "No vendor with this GSTIN/name. Select one or create the vendor."
            issues.append({"code": "VENDOR_NOT_MATCHED", "message": doc.vendor_match_message})

    # duplicates
    inv_no = fields["invoice_number"]["value"]
    if inv_no and doc.matched_vendor_id:
        if db.query(VendorBill).filter(VendorBill.company_id == doc.company_id, VendorBill.vendor_id == doc.matched_vendor_id,
                                       VendorBill.bill_number == inv_no).first():
            issues.append({"code": "DUPLICATE_BILL", "message": f"A bill {inv_no} already exists for this vendor."})
        other = db.query(InvoiceDocument).filter(InvoiceDocument.company_id == doc.company_id, InvoiceDocument.id != doc.id,
                                                 InvoiceDocument.matched_vendor_id == doc.matched_vendor_id,
                                                 InvoiceDocument.review_status != "DISCARDED").all()
        dup = [o.id for o in other if (o.extracted_fields or {}).get("invoice_number", {}).get("value") == inv_no]
        if dup:
            warnings.append({"code": "POSSIBLE_DUPLICATE_UPLOAD", "message": f"Same vendor and invoice number as upload #{dup[0]}."})

    doc.extracted_fields = fields
    doc.validation_status = "REVIEW_REQUIRED" if issues else "PASSED"
    doc.validation_results = {"status": doc.validation_status, "issues": issues, "warnings": warnings, "checks_passed": checks}
    doc.validation_message = (f"{len(issues)} issue(s) to check" if issues else
                              f"All checks passed, {len(warnings)} warning(s)" if warnings else "All checks passed")


def process_document(doc_id: int) -> None:
    db = SessionLocal()
    try:
        if not _claim(db, doc_id):
            return
        doc = db.get(InvoiceDocument, doc_id)
        try:
            content = file_path(doc.storage_key).read_bytes()
            run_extraction(db, doc, content)
            doc.automation_status = "READY"
        except ExtractionError as e:
            db.rollback()
            doc = db.get(InvoiceDocument, doc_id)
            doc.automation_status, doc.automation_error = "FAILED", str(e)
        except Exception as e:
            log.exception("invoice %s failed", doc_id)
            db.rollback()
            doc = db.get(InvoiceDocument, doc_id)
            doc.automation_status, doc.automation_error = "FAILED", f"{type(e).__name__}: {e}"[:2000]
        doc.processed_at = datetime.utcnow()
        db.commit()
    finally:
        db.close()


def recover_stuck_jobs() -> int:
    """Called at API start-up: re-queue jobs lost when the server stopped."""
    db = SessionLocal()
    try:
        cutoff = datetime.utcnow() - STALE_AFTER
        stale = db.query(InvoiceDocument).filter(
            (InvoiceDocument.automation_status == "QUEUED")
            | ((InvoiceDocument.automation_status == "PROCESSING") & (InvoiceDocument.processing_started_at < cutoff))
        ).all()
        ids = []
        for d in stale:
            d.automation_status = "QUEUED"
            ids.append(d.id)
        db.commit()
    except Exception:
        log.exception("could not recover invoice jobs")
        return 0
    finally:
        db.close()
    for i in ids:
        enqueue(i)
    return len(ids)
