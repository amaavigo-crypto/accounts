
import os
import json
import re

from pathlib import Path
from uuid import uuid4
from datetime import datetime, date
from decimal import Decimal, InvalidOperation

import fitz
from groq import Groq

from fastapi import (
    APIRouter, BackgroundTasks, Depends,
    File, HTTPException, UploadFile
)
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.deps import Scope, get_scope
from app.database import get_db, SessionLocal
from app.modules.invoice_processing.models import InvoiceDocument
from app.modules.vendor_management.models import Vendor
from app.modules.accounts_payable.models import VendorBill

router = APIRouter(
    prefix="/api/invoice-processing",
    tags=["Invoice Processing"]
)

UPLOAD_ROOT = (
    Path(__file__).resolve().parents[3] / "uploads" / "invoices"
)

MAX_FILE_SIZE = 10 * 1024 * 1024

GROQ_MODEL = os.getenv(
    "GROQ_MODEL", "openai/gpt-oss-120b"
)


# -----------------------------------------
# AI JSON SCHEMA
# -----------------------------------------

def nullable_string():
    return {"type": ["string", "null"]}


def build_invoice_schema():
    line_item_properties = {
        "description": nullable_string(),
        "hsn_sac": nullable_string(),
        "quantity": nullable_string(),
        "unit": nullable_string(),
        "rate": nullable_string(),
        "taxable_amount": nullable_string(),
        "cgst_rate": nullable_string(),
        "cgst_amount": nullable_string(),
        "sgst_rate": nullable_string(),
        "sgst_amount": nullable_string(),
        "igst_rate": nullable_string(),
        "igst_amount": nullable_string(),
        "total_amount": nullable_string()
    }

    return {
        "type": "object",
        "properties": {
            "vendor_name": nullable_string(),
            "vendor_gstin": nullable_string(),
            "invoice_number": nullable_string(),
            "invoice_date": nullable_string(),
            "due_date": nullable_string(),
            "po_number": nullable_string(),
            "currency": nullable_string(),
            "place_of_supply": nullable_string(),
            "subtotal": nullable_string(),
            "discount": nullable_string(),
            "taxable_amount": nullable_string(),
            "cgst_amount": nullable_string(),
            "sgst_amount": nullable_string(),
            "igst_amount": nullable_string(),
            "cess_amount": nullable_string(),
            "round_off": nullable_string(),
            "total_tax": nullable_string(),
            "grand_total": nullable_string(),
            "amount_in_words": nullable_string(),
            "line_items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": line_item_properties,
                    "required": list(line_item_properties.keys()),
                    "additionalProperties": False
                }
            }
        },
        "required": [
            "vendor_name",
            "vendor_gstin",
            "invoice_number",
            "invoice_date",
            "due_date",
            "po_number",
            "currency",
            "place_of_supply",
            "subtotal",
            "discount",
            "taxable_amount",
            "cgst_amount",
            "sgst_amount",
            "igst_amount",
            "cess_amount",
            "round_off",
            "total_tax",
            "grand_total",
            "amount_in_words",
            "line_items"
        ],
        "additionalProperties": False
    }


# -----------------------------------------
# COMMON HELPERS
# -----------------------------------------


def invoice_response(invoice):
    return {
        "id": invoice.id,
        "original_filename": invoice.original_filename,
        "content_type": invoice.content_type,
        "file_size": invoice.file_size,

        # PDF extraction
        "processing_status": invoice.processing_status,
        "extracted_at": invoice.extracted_at,
        "extraction_error": invoice.extraction_error,

        # AI extraction
        "ai_extraction_status": invoice.ai_extraction_status,
        "ai_extracted_at": invoice.ai_extracted_at,
        "ai_extraction_error": invoice.ai_extraction_error,
        "ai_extraction_model": invoice.ai_extraction_model,

        # Vendor matching
        "matched_vendor_id": invoice.matched_vendor_id,
        "vendor_match_status": invoice.vendor_match_status,
        "vendor_match_method": invoice.vendor_match_method,
        "vendor_match_message": invoice.vendor_match_message,
        "vendor_matched_at": invoice.vendor_matched_at,

        # Automation
        "automation_status": invoice.automation_status,
        "automation_error": invoice.automation_error,
        "processed_at": invoice.processed_at,

        # Validation
        "validation_status": invoice.validation_status,
        "validation_results": invoice.validation_results,
        "validation_message": invoice.validation_message,

        # Accountant review
        "review_status": invoice.review_status,
        "reviewed_data": invoice.reviewed_data,
        "reviewed_by": invoice.reviewed_by,
        "reviewed_at": invoice.reviewed_at,

        # Approval
        "approved_by": invoice.approved_by,
        "approved_at": invoice.approved_at,
        "approved_vendor_bill_id": invoice.approved_vendor_bill_id,

        "uploaded_at": invoice.uploaded_at,
    }



def get_invoice_or_404(db, invoice_id, tenant_id, company_id):
    invoice = db.query(InvoiceDocument).filter(
        InvoiceDocument.id == invoice_id,
        InvoiceDocument.tenant_id == tenant_id,
        InvoiceDocument.company_id == company_id
    ).first()

    if not invoice:
        raise HTTPException(404, "Invoice not found")

    return invoice


def get_safe_file_path(storage_key):
    root = UPLOAD_ROOT.resolve()
    file_path = (root / storage_key).resolve()

    if not file_path.is_relative_to(root):
        raise HTTPException(400, "Invalid invoice storage path")

    return file_path


def normalize_gstin(value):
    if not value:
        return None

    return re.sub(r"\s+", "", value).upper()


def normalize_vendor_name(value):
    if not value:
        return None

    return " ".join(value.strip().casefold().split())


def parse_money(value):
    if value is None or str(value).strip() == "":
        return None

    cleaned = str(value).strip().replace(",", "")
    negative = cleaned.startswith("(") and cleaned.endswith(")")

    if negative:
        cleaned = cleaned[1:-1]

    cleaned = re.sub(r"[^0-9.\-]", "", cleaned)

    if not cleaned:
        return None

    amount = Decimal(cleaned)
    return -abs(amount) if negative else amount


def extract_pdf_text_auto(invoice):
    file_path = get_safe_file_path(invoice.storage_key)

    if not file_path.is_file():
        raise FileNotFoundError("Invoice PDF file not found")

    page_texts = []

    with fitz.open(file_path) as pdf:
        for page_number, page in enumerate(pdf, start=1):
            page_texts.append(
                f"--- Page {page_number} ---\n{page.get_text('text').strip()}"
            )

    extracted_text = "\n\n".join(page_texts).strip()

    if not extracted_text:
        invoice.processing_status = "NEEDS_OCR"
        invoice.extraction_error = "No embedded text found. OCR is required."
        return False

    invoice.extracted_text = extracted_text
    invoice.extracted_at = datetime.utcnow()
    invoice.processing_status = "EXTRACTED"
    invoice.extraction_error = None
    return True


def ai_extract_auto(invoice):
    api_key = os.getenv("GROQ_API_KEY")

    if not api_key:
        raise ValueError("GROQ_API_KEY is not configured")

    client = Groq(api_key=api_key)

    response = client.chat.completions.create(
        model=GROQ_MODEL,
        messages=[
            {
                "role": "system",
                "content": """
Extract invoice information only from the supplied text.
Never invent missing information. Return null for missing fields.
Return monetary values as strings and dates as YYYY-MM-DD.
Do not calculate missing taxes or totals.
Extract every visible line item.
Do not include bank account details.
"""
            },
            {
                "role": "user",
                "content": (
                    "Extract invoice information:\n\n"
                    + invoice.extracted_text[:50000]
                )
            }
        ],
        response_format={
            "type": "json_schema",
            "json_schema": {
                "name": "invoice_extraction",
                "strict": True,
                "schema": build_invoice_schema()
            }
        },
        reasoning_effort="low",
        max_completion_tokens=6000
    )

    result_text = response.choices[0].message.content

    if not result_text:
        raise ValueError("Groq returned an empty response")

    invoice.ai_extracted_data = json.loads(result_text)
    invoice.ai_extraction_status = "COMPLETED"
    invoice.ai_extracted_at = datetime.utcnow()
    invoice.ai_extraction_error = None
    invoice.ai_extraction_model = GROQ_MODEL

    invoice.matched_vendor_id = None
    invoice.vendor_match_status = "NOT_CHECKED"
    invoice.vendor_match_method = None
    invoice.vendor_match_message = None
    invoice.vendor_matched_at = None


def match_vendor_auto(db, invoice):
    data = invoice.ai_extracted_data or {}

    gstin = normalize_gstin(data.get("vendor_gstin"))
    name = normalize_vendor_name(data.get("vendor_name"))

    vendors = db.query(Vendor).filter(
        Vendor.tenant_id == invoice.tenant_id,
        Vendor.company_id == invoice.company_id
    ).all()

    matches = []

    if gstin:
        matches = [
            v for v in vendors
            if normalize_gstin(v.gstin) == gstin
        ]
        invoice.vendor_match_method = "GSTIN_EXACT"

    elif name:
        matches = [
            v for v in vendors
            if normalize_vendor_name(v.name) == name
        ]
        invoice.vendor_match_method = "NAME_EXACT"

    if len(matches) == 1:
        invoice.matched_vendor_id = matches[0].id
        invoice.vendor_match_status = "MATCHED"
        invoice.vendor_match_message = (
            f"Matched with vendor: {matches[0].name}"
        )
    elif len(matches) > 1:
        invoice.matched_vendor_id = None
        invoice.vendor_match_status = "REVIEW_REQUIRED"
        invoice.vendor_match_message = "Multiple vendor matches found."
    else:
        invoice.matched_vendor_id = None
        invoice.vendor_match_status = "NOT_MATCHED"
        invoice.vendor_match_message = "No exact vendor match found."

    invoice.vendor_matched_at = datetime.utcnow()


def validate_invoice_auto(db, invoice):
    data = invoice.ai_extracted_data or {}
    issues = []
    warnings = []
    checks = []

    # Required fields
    required = {
        "vendor_name": "Vendor name",
        "invoice_number": "Invoice number",
        "invoice_date": "Invoice date",
        "grand_total": "Grand total"
    }

    missing = [
        label for field, label in required.items()
        if not data.get(field) or not str(data[field]).strip()
    ]

    if missing:
        issues.append({
            "code": "MISSING_REQUIRED_FIELDS",
            "message": "Missing: " + ", ".join(missing)
        })
    else:
        checks.append("Required fields are present.")

    # Date validation
    invoice_date = None
    due_date = None

    try:
        if data.get("invoice_date"):
            invoice_date = date.fromisoformat(data["invoice_date"])
    except (ValueError, TypeError):
        issues.append({
            "code": "INVALID_INVOICE_DATE",
            "message": "Invoice date is invalid."
        })

    try:
        if data.get("due_date"):
            due_date = date.fromisoformat(data["due_date"])
    except (ValueError, TypeError):
        issues.append({
            "code": "INVALID_DUE_DATE",
            "message": "Due date is invalid."
        })

    if invoice_date and due_date and due_date < invoice_date:
        issues.append({
            "code": "INVALID_DATE_ORDER",
            "message": "Due date is earlier than invoice date."
        })

    # GSTIN format
    gstin = normalize_gstin(data.get("vendor_gstin"))

    if gstin and not re.fullmatch(
        r"[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]",
        gstin
    ):
        issues.append({
            "code": "INVALID_GSTIN",
            "message": "Vendor GSTIN format is invalid."
        })

    # Vendor matching
    if invoice.vendor_match_status != "MATCHED":
        issues.append({
            "code": "VENDOR_NOT_MATCHED",
            "message": invoice.vendor_match_message or
                       "Vendor needs review."
        })
    else:
        vendor = db.query(Vendor).filter(
            Vendor.id == invoice.matched_vendor_id,
            Vendor.tenant_id == invoice.tenant_id,
            Vendor.company_id == invoice.company_id
        ).first()

        if not vendor:
            issues.append({
                "code": "VENDOR_NOT_FOUND",
                "message": "Matched vendor record was not found."
            })
        elif gstin and vendor.gstin:
            if gstin != normalize_gstin(vendor.gstin):
                issues.append({
                    "code": "GSTIN_MISMATCH",
                    "message": "Invoice GSTIN differs from vendor GSTIN."
                })

    # Decimal-based amount checks
    def amount(field):
        value = data.get(field)
        if value is None or str(value).strip() == "":
            return None
        try:
            return Decimal(str(value).replace(",", "").replace("₹", "").strip())
        except (InvalidOperation, ValueError):
            issues.append({
                "code": "INVALID_AMOUNT",
                "message": f"{field} is not a valid amount."
            })
            return None

    taxable = amount("taxable_amount")
    total_tax = amount("total_tax")
    grand_total = amount("grand_total")
    round_off = amount("round_off") or Decimal("0")

    tax_fields = [
        "cgst_amount", "sgst_amount",
        "igst_amount", "cess_amount"
    ]
    tax_values = [amount(field) for field in tax_fields]

    if total_tax is not None and any(v is not None for v in tax_values):
        tax_sum = sum(
            (v or Decimal("0") for v in tax_values),
            Decimal("0")
        )
        if abs(tax_sum - total_tax) > Decimal("0.02"):
            issues.append({
                "code": "TAX_TOTAL_MISMATCH",
                "message": "Individual taxes do not equal total tax."
            })

    if taxable is not None and total_tax is not None and grand_total is not None:
        expected = taxable + total_tax + round_off
        if abs(expected - grand_total) > Decimal("0.02"):
            issues.append({
                "code": "GRAND_TOTAL_MISMATCH",
                "message": "Invoice amount arithmetic does not match."
            })
        else:
            checks.append("Grand total arithmetic is consistent.")
    else:
        warnings.append({
            "code": "AMOUNT_CHECK_INCOMPLETE",
            "message": "Not all amount fields were available for arithmetic checks."
        })

    if not data.get("vendor_gstin"):
        warnings.append({
            "code": "GSTIN_MISSING",
            "message": "Vendor GSTIN was not extracted."
        })

    status = "REVIEW_REQUIRED" if issues else "PASSED"

    invoice.validation_status = status
    invoice.validation_results = {
        "status": status,
        "issues": issues,
        "warnings": warnings,
        "checks_passed": checks
    }
    invoice.validation_message = (
        f"{len(issues)} issue(s) require review."
        if issues else
        f"Validation passed with {len(warnings)} warning(s)."
        if warnings else
        "All available validation checks passed."
    )


def process_invoice_pipeline(invoice_id, tenant_id, company_id):
    db = SessionLocal()

    try:
        invoice = db.query(InvoiceDocument).filter(
            InvoiceDocument.id == invoice_id,
            InvoiceDocument.tenant_id == tenant_id,
            InvoiceDocument.company_id == company_id
        ).first()

        if not invoice:
            return

        invoice.automation_status = "PROCESSING"
        invoice.automation_error = None
        db.commit()

        # 1. Extract PDF text
        if not extract_pdf_text_auto(invoice):
            invoice.automation_status = "REVIEW_REQUIRED"
            invoice.validation_status = "REVIEW_REQUIRED"
            invoice.validation_message = "OCR is required for this PDF."
            invoice.processed_at = datetime.utcnow()
            db.commit()
            return

        db.commit()

        # 2. AI extraction
        invoice.ai_extraction_status = "PROCESSING"
        db.commit()

        ai_extract_auto(invoice)
        db.commit()

        # 3. Vendor matching
        match_vendor_auto(db, invoice)
        db.commit()

        # 4. Invoice validation
        validate_invoice_auto(db, invoice)

        invoice.automation_status = (
            "COMPLETED"
            if invoice.validation_status == "PASSED"
            else "REVIEW_REQUIRED"
        )
        invoice.processed_at = datetime.utcnow()
        db.commit()

    except Exception as error:
        db.rollback()

        invoice = db.query(InvoiceDocument).filter(
            InvoiceDocument.id == invoice_id,
            InvoiceDocument.tenant_id == tenant_id,
            InvoiceDocument.company_id == company_id
        ).first()

        if invoice:
            invoice.automation_status = "FAILED"
            invoice.automation_error = str(error)[:2000]
            invoice.processed_at = datetime.utcnow()
            db.commit()

    finally:
        db.close()

# -----------------------------------------
# UPLOAD INVOICE
# -----------------------------------------


@router.post("/upload")
async def upload_invoice(
    background_tasks: BackgroundTasks,
    tenant_id: int,
    company_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db)
):
    original_filename = (
        (file.filename or "").replace("\\", "/").split("/")[-1]
    )

    if not original_filename or len(original_filename) > 255:
        raise HTTPException(400, "Invalid filename")

    if Path(original_filename).suffix.lower() != ".pdf":
        raise HTTPException(400, "Only PDF invoices are supported")

    content = await file.read(MAX_FILE_SIZE + 1)

    if len(content) > MAX_FILE_SIZE:
        raise HTTPException(413, "File size cannot exceed 10 MB")

    if not content.startswith(b"%PDF-"):
        raise HTTPException(400, "The uploaded file is not a valid PDF")

    storage_key = f"{tenant_id}/{company_id}/{uuid4().hex}.pdf"
    file_path = get_safe_file_path(storage_key)
    file_path.parent.mkdir(parents=True, exist_ok=True)

    try:
        file_path.write_bytes(content)

        invoice = InvoiceDocument(
            tenant_id=tenant_id,
            company_id=company_id,
            original_filename=original_filename,
            storage_key=storage_key,
            content_type="application/pdf",
            file_size=len(content),
            processing_status="UPLOADED",
            ai_extraction_status="PENDING",
            vendor_match_status="NOT_CHECKED",
            automation_status="QUEUED",
            validation_status="NOT_CHECKED"
        )

        db.add(invoice)
        db.commit()
        db.refresh(invoice)

        background_tasks.add_task(
            process_invoice_pipeline,
            invoice.id,
            tenant_id,
            company_id
        )

        return {
            "message": "Invoice uploaded successfully. Automatic processing has been queued.",
            "invoice": invoice_response(invoice)
        }

    except Exception:
        db.rollback()

        if file_path.exists():
            file_path.unlink()

        raise HTTPException(500, "Could not save invoice")

    finally:
        await file.close()



# -----------------------------------------
# LIST INVOICES
# -----------------------------------------

@router.get("/")
def list_invoices(
    tenant_id: int,
    company_id: int,
    db: Session = Depends(get_db)
):
    invoices = db.query(InvoiceDocument).filter(
        InvoiceDocument.tenant_id == tenant_id,
        InvoiceDocument.company_id == company_id
    ).order_by(
        InvoiceDocument.uploaded_at.desc()
    ).all()

    return [invoice_response(invoice) for invoice in invoices]


# -----------------------------------------
# INVOICE DETAILS
# -----------------------------------------

@router.get("/{invoice_id}")
def get_invoice(
    invoice_id: int,
    tenant_id: int,
    company_id: int,
    db: Session = Depends(get_db)
):
    invoice = get_invoice_or_404(
        db, invoice_id, tenant_id, company_id
    )

    return invoice_response(invoice)


# -----------------------------------------
# EXTRACT PDF TEXT
# -----------------------------------------

@router.post("/{invoice_id}/extract")
def extract_invoice_text(
    invoice_id: int,
    tenant_id: int,
    company_id: int,
    db: Session = Depends(get_db)
):
    invoice = get_invoice_or_404(
        db, invoice_id, tenant_id, company_id
    )

    file_path = get_safe_file_path(invoice.storage_key)

    if not file_path.is_file():
        raise HTTPException(404, "Invoice PDF file not found")

    invoice.processing_status = "PROCESSING"
    invoice.extraction_error = None
    db.commit()

    try:
        page_texts = []

        with fitz.open(file_path) as pdf:
            for page_number, page in enumerate(pdf, start=1):
                text = page.get_text("text")
                page_texts.append(
                    f"--- Page {page_number} ---\n{text.strip()}"
                )

        extracted_text = "\n\n".join(page_texts).strip()

        if not extracted_text:
            invoice.processing_status = "NEEDS_OCR"
            invoice.extracted_text = None
            invoice.extracted_at = None
            invoice.extraction_error = (
                "No embedded text found. OCR is required for this PDF."
            )
        else:
            invoice.extracted_text = extracted_text
            invoice.extracted_at = datetime.utcnow()
            invoice.processing_status = "EXTRACTED"
            invoice.extraction_error = None

        db.commit()
        db.refresh(invoice)

        return {
            "message": "PDF extraction completed",
            "invoice": invoice_response(invoice),
            "extracted_text": invoice.extracted_text
        }

    except Exception as error:
        db.rollback()

        invoice = get_invoice_or_404(
            db, invoice_id, tenant_id, company_id
        )
        invoice.processing_status = "FAILED"
        invoice.extraction_error = str(error)[:2000]
        db.commit()

        raise HTTPException(500, "PDF text extraction failed")


# -----------------------------------------
# VIEW EXTRACTED TEXT
# -----------------------------------------

@router.get("/{invoice_id}/text")
def get_extracted_text(
    invoice_id: int,
    tenant_id: int,
    company_id: int,
    db: Session = Depends(get_db)
):
    invoice = get_invoice_or_404(
        db, invoice_id, tenant_id, company_id
    )

    return {
        "id": invoice.id,
        "original_filename": invoice.original_filename,
        "processing_status": invoice.processing_status,
        "extracted_text": invoice.extracted_text,
        "extracted_at": invoice.extracted_at,
        "extraction_error": invoice.extraction_error
    }


# -----------------------------------------
# AI STRUCTURED INVOICE EXTRACTION
# -----------------------------------------

@router.post("/{invoice_id}/ai-extract")
def ai_extract_invoice(
    invoice_id: int,
    tenant_id: int,
    company_id: int,
    db: Session = Depends(get_db)
):
    invoice = get_invoice_or_404(
        db, invoice_id, tenant_id, company_id
    )

    if not invoice.extracted_text:
        raise HTTPException(
            400, "Extract PDF text before running AI extraction"
        )

    api_key = os.getenv("GROQ_API_KEY")

    if not api_key:
        raise HTTPException(500, "GROQ_API_KEY is not configured")

    invoice.ai_extraction_status = "PROCESSING"
    invoice.ai_extraction_error = None
    db.commit()

    try:
        client = Groq(api_key=api_key)

        response = client.chat.completions.create(
            model=GROQ_MODEL,
            messages=[
                {
                    "role": "system",
                    "content": """
You are an expert invoice data extraction assistant.

Extract information only from the supplied invoice text.

Rules:
1. Never invent or assume invoice information.
2. If a field is missing, return null.
3. Return monetary values and quantities as strings.
4. Preserve original numeric values accurately.
5. Dates must use YYYY-MM-DD format when identifiable.
6. Do not calculate missing taxes or totals.
7. Extract every visible invoice line item.
8. Do not include bank account details.
9. Return only information supported by the invoice.
"""
                },
                {
                    "role": "user",
                    "content": (
                        "Extract the invoice information from this text:\n\n"
                        + invoice.extracted_text[:50000]
                    )
                }
            ],
            response_format={
                "type": "json_schema",
                "json_schema": {
                    "name": "invoice_extraction",
                    "strict": True,
                    "schema": build_invoice_schema()
                }
            },
            reasoning_effort="low",
            max_completion_tokens=6000
        )

        result_text = response.choices[0].message.content

        if not result_text:
            raise ValueError("Groq returned an empty response")

        extracted_data = json.loads(result_text)

        invoice.ai_extracted_data = extracted_data
        invoice.ai_extraction_status = "COMPLETED"
        invoice.ai_extracted_at = datetime.utcnow()
        invoice.ai_extraction_error = None
        invoice.ai_extraction_model = GROQ_MODEL

        # Previous vendor match is no longer valid after new extraction.
        invoice.matched_vendor_id = None
        invoice.vendor_match_status = "NOT_CHECKED"
        invoice.vendor_match_method = None
        invoice.vendor_match_message = None
        invoice.vendor_matched_at = None

        db.commit()
        db.refresh(invoice)

        return {
            "message": "AI invoice extraction completed",
            "invoice_id": invoice.id,
            "ai_extraction_status": invoice.ai_extraction_status,
            "ai_extraction_model": invoice.ai_extraction_model,
            "ai_extracted_data": invoice.ai_extracted_data
        }

    except Exception:
        db.rollback()

        invoice = get_invoice_or_404(
            db, invoice_id, tenant_id, company_id
        )

        invoice.ai_extraction_status = "FAILED"
        invoice.ai_extraction_error = "AI invoice extraction failed"
        invoice.ai_extracted_at = None

        db.commit()

        raise HTTPException(
            500,
            "AI invoice extraction failed. Check the invoice status for details."
        )


# -----------------------------------------
# VIEW AI EXTRACTED DATA
# -----------------------------------------

@router.get("/{invoice_id}/ai-data")
def get_ai_extracted_data(
    invoice_id: int,
    tenant_id: int,
    company_id: int,
    db: Session = Depends(get_db)
):
    invoice = get_invoice_or_404(
        db, invoice_id, tenant_id, company_id
    )

    return {
        "invoice_id": invoice.id,
        "original_filename": invoice.original_filename,
        "ai_extraction_status": invoice.ai_extraction_status,
        "ai_extraction_model": invoice.ai_extraction_model,
        "ai_extracted_at": invoice.ai_extracted_at,
        "ai_extraction_error": invoice.ai_extraction_error,
        "ai_extracted_data": invoice.ai_extracted_data
    }


# -----------------------------------------
# MATCH INVOICE WITH EXISTING VENDOR
# -----------------------------------------

@router.post("/{invoice_id}/match-vendor")
def match_invoice_vendor(
    invoice_id: int,
    tenant_id: int,
    company_id: int,
    db: Session = Depends(get_db)
):
    invoice = get_invoice_or_404(
        db, invoice_id, tenant_id, company_id
    )

    if invoice.ai_extraction_status != "COMPLETED":
        raise HTTPException(
            400, "Complete AI extraction before vendor matching"
        )

    data = invoice.ai_extracted_data or {}

    extracted_gstin = normalize_gstin(data.get("vendor_gstin"))
    extracted_name = normalize_vendor_name(data.get("vendor_name"))

    if not extracted_gstin and not extracted_name:
        raise HTTPException(
            400, "Invoice does not contain a vendor GSTIN or vendor name"
        )

    vendors = db.query(Vendor).filter(
        Vendor.tenant_id == tenant_id,
        Vendor.company_id == company_id
    ).all()

    matches = []
    match_method = None

    # Rule 1: GSTIN exact match has priority.
    if extracted_gstin:
        matches = [
            vendor for vendor in vendors
            if normalize_gstin(vendor.gstin) == extracted_gstin
        ]
        match_method = "GSTIN_EXACT"

    # Rule 2: Name exact match only when GSTIN is absent.
    elif extracted_name:
        matches = [
            vendor for vendor in vendors
            if normalize_vendor_name(vendor.name) == extracted_name
        ]
        match_method = "NAME_EXACT"

    if len(matches) == 1:
        matched_vendor = matches[0]

        invoice.matched_vendor_id = matched_vendor.id
        invoice.vendor_match_status = "MATCHED"
        invoice.vendor_match_method = match_method
        invoice.vendor_match_message = (
            f"Matched with existing vendor: {matched_vendor.name}"
        )

    elif len(matches) > 1:
        invoice.matched_vendor_id = None
        invoice.vendor_match_status = "REVIEW_REQUIRED"
        invoice.vendor_match_method = match_method
        invoice.vendor_match_message = (
            f"{len(matches)} vendors matched. Manual review required."
        )

    else:
        invoice.matched_vendor_id = None
        invoice.vendor_match_status = "NOT_MATCHED"
        invoice.vendor_match_method = match_method
        invoice.vendor_match_message = (
            "No exact vendor match found. Review or create vendor manually."
        )

    invoice.vendor_matched_at = datetime.utcnow()

    db.commit()
    db.refresh(invoice)

    return {
        "message": "Vendor matching completed",
        "invoice_id": invoice.id,
        "vendor_match_status": invoice.vendor_match_status,
        "vendor_match_method": invoice.vendor_match_method,
        "vendor_match_message": invoice.vendor_match_message,
        "matched_vendor": (
            {
                "id": matches[0].id,
                "name": matches[0].name,
                "gstin": matches[0].gstin
            }
            if len(matches) == 1 else None
        ),
        "possible_matches": [
            {
                "id": vendor.id,
                "name": vendor.name,
                "gstin": vendor.gstin
            }
            for vendor in matches
        ]
    }


# -----------------------------------------
# VIEW VENDOR MATCH RESULT
# -----------------------------------------

@router.get("/{invoice_id}/vendor-match")
def get_vendor_match(
    invoice_id: int,
    tenant_id: int,
    company_id: int,
    db: Session = Depends(get_db)
):
    invoice = get_invoice_or_404(
        db, invoice_id, tenant_id, company_id
    )

    matched_vendor = None

    if invoice.matched_vendor_id:
        vendor = db.query(Vendor).filter(
            Vendor.id == invoice.matched_vendor_id,
            Vendor.tenant_id == tenant_id,
            Vendor.company_id == company_id
        ).first()

        if vendor:
            matched_vendor = {
                "id": vendor.id,
                "name": vendor.name,
                "gstin": vendor.gstin
            }

    return {
        "invoice_id": invoice.id,
        "vendor_match_status": invoice.vendor_match_status,
        "vendor_match_method": invoice.vendor_match_method,
        "vendor_match_message": invoice.vendor_match_message,
        "vendor_matched_at": invoice.vendor_matched_at,
        "matched_vendor": matched_vendor
    }


# -----------------------------------------
# VIEW / DOWNLOAD PDF
# -----------------------------------------

@router.get("/{invoice_id}/file")
def get_invoice_file(
    invoice_id: int,
    tenant_id: int,
    company_id: int,
    db: Session = Depends(get_db)
):
    invoice = get_invoice_or_404(
        db, invoice_id, tenant_id, company_id
    )

    file_path = get_safe_file_path(invoice.storage_key)

    if not file_path.is_file():
        raise HTTPException(404, "Invoice file not found")

    return FileResponse(
        path=file_path,
        media_type="application/pdf",
        filename=invoice.original_filename
    )


# -----------------------------------------
# ACCOUNTANT REVIEW
# -----------------------------------------

@router.get("/{invoice_id}/review")
def get_invoice_review(
    invoice_id: int,
    tenant_id: int,
    company_id: int,
    db: Session = Depends(get_db)
):
    invoice = get_invoice_or_404(
        db, invoice_id, tenant_id, company_id
    )

    if invoice.ai_extraction_status != "COMPLETED":
        raise HTTPException(400, "Invoice AI processing is not complete")

    return {
        "invoice_id": invoice.id,
        "review_status": invoice.review_status,
        "ai_extracted_data": invoice.ai_extracted_data or {},
        "reviewed_data": invoice.reviewed_data or invoice.ai_extracted_data or {},
        "matched_vendor_id": invoice.matched_vendor_id,
        "vendor_match_status": invoice.vendor_match_status,
        "validation_status": invoice.validation_status,
        "validation_results": invoice.validation_results,
        "approved_vendor_bill_id": invoice.approved_vendor_bill_id
    }


# -----------------------------------------
# SAVE ACCOUNTANT CORRECTIONS
# -----------------------------------------

@router.put("/{invoice_id}/review")
def save_invoice_review(
    invoice_id: int,
    data: dict,
    tenant_id: int,
    company_id: int,
    scope: Scope = Depends(get_scope),
    db: Session = Depends(get_db)
):
    invoice = get_invoice_or_404(
        db, invoice_id, tenant_id, company_id
    )

    if invoice.approved_vendor_bill_id:
        raise HTTPException(400, "This invoice has already been approved")

    if invoice.ai_extraction_status != "COMPLETED":
        raise HTTPException(400, "AI extraction must be completed first")

    reviewed_data = data.get("reviewed_data")
    vendor_id = data.get("vendor_id")
    reviewed_by = scope.actor

    if not isinstance(reviewed_data, dict):
        raise HTTPException(400, "reviewed_data must be an object")

    # Verify selected vendor belongs to this tenant and company.
    vendor = db.query(Vendor).filter(
        Vendor.id == vendor_id,
        Vendor.tenant_id == tenant_id,
        Vendor.company_id == company_id
    ).first()

    if not vendor:
        raise HTTPException(400, "Select a valid vendor")

    reviewed_data = dict(reviewed_data)
    reviewed_data["vendor_id"] = vendor.id

    invoice.reviewed_data = reviewed_data
    invoice.reviewed_by = str(reviewed_by)[:150]
    invoice.reviewed_at = datetime.utcnow()
    invoice.review_status = "READY_FOR_APPROVAL"
    invoice.matched_vendor_id = vendor.id
    invoice.vendor_match_status = "MATCHED"
    invoice.vendor_match_method = "ACCOUNTANT_SELECTED"
    invoice.vendor_match_message = f"Selected by accountant: {vendor.name}"
    invoice.vendor_matched_at = datetime.utcnow()

    db.commit()
    db.refresh(invoice)

    return {
        "message": "Invoice review saved",
        "invoice_id": invoice.id,
        "review_status": invoice.review_status,
        "vendor_id": vendor.id,
        "vendor_name": vendor.name
    }


# -----------------------------------------
# APPROVE INVOICE AND CREATE AP BILL
# -----------------------------------------

@router.post("/{invoice_id}/approve")
def approve_invoice(
    invoice_id: int,
    data: dict,
    tenant_id: int,
    company_id: int,
    scope: Scope = Depends(get_scope),
    db: Session = Depends(get_db)
):
    invoice = get_invoice_or_404(
        db, invoice_id, tenant_id, company_id
    )

    if invoice.reviewed_by and invoice.reviewed_by == scope.actor and not invoice.approved_vendor_bill_id:
        raise HTTPException(403, "Maker-checker: the reviewer cannot also approve this bill")

    # Prevent repeated approval.
    if invoice.approved_vendor_bill_id:
        return {
            "message": "Invoice has already been approved",
            "bill_id": invoice.approved_vendor_bill_id
        }

    if invoice.review_status != "READY_FOR_APPROVAL":
        raise HTTPException(400, "Save accountant review before approval")

    reviewed = invoice.reviewed_data or {}

    vendor_id = reviewed.get("vendor_id")
    vendor = db.query(Vendor).filter(
        Vendor.id == vendor_id,
        Vendor.tenant_id == tenant_id,
        Vendor.company_id == company_id
    ).first()

    if not vendor:
        raise HTTPException(400, "A valid vendor must be selected")

    # Required fields must be supplied by AI or accountant.
    required_fields = [
        "invoice_number",
        "invoice_date",
        "due_date",
        "taxable_amount",
        "total_tax",
        "grand_total"
    ]

    missing = [
        field for field in required_fields
        if reviewed.get(field) is None
        or str(reviewed.get(field)).strip() == ""
    ]

    if missing:
        raise HTTPException(
            400,
            detail=f"Complete these fields before approval: {', '.join(missing)}"
        )

    try:
        bill_date = date.fromisoformat(str(reviewed["invoice_date"]))
        due_date = date.fromisoformat(str(reviewed["due_date"]))

        subtotal = Decimal(str(reviewed["taxable_amount"]).replace(",", "").replace("₹", "").strip())
        tax_amount = Decimal(str(reviewed["total_tax"]).replace(",", "").replace("₹", "").strip())
        grand_total = Decimal(str(reviewed["grand_total"]).replace(",", "").replace("₹", "").strip())

    except (ValueError, TypeError, InvalidOperation):
        raise HTTPException(400, "Invalid date or amount in reviewed invoice")

    if due_date < bill_date:
        raise HTTPException(400, "Due date cannot be before invoice date")

    if subtotal < 0 or tax_amount < 0 or grand_total <= 0:
        raise HTTPException(400, "Invoice amounts must be valid positive amounts")

    if abs((subtotal + tax_amount) - grand_total) > Decimal("0.02"):
        raise HTTPException(
            400,
            "Taxable amount + total tax does not equal grand total. Correct the values before approval."
        )

    bill_number = str(reviewed["invoice_number"]).strip()

    existing = db.query(VendorBill).filter(
        VendorBill.tenant_id == tenant_id,
        VendorBill.company_id == company_id,
        VendorBill.vendor_id == vendor.id,
        VendorBill.bill_number == bill_number
    ).first()

    if existing:
        raise HTTPException(
            409,
            "A bill with this number already exists for this vendor"
        )

    currency = str(reviewed.get("currency") or "INR").upper().strip()
    if len(currency) != 3:
        raise HTTPException(400, "Currency must be a 3-letter code")

    bill = VendorBill(
        tenant_id=tenant_id,
        company_id=company_id,
        vendor_id=vendor.id,
        bill_number=bill_number,
        bill_date=bill_date,
        due_date=due_date,
        description=(
            str(reviewed.get("description") or "").strip()
            or f"Invoice {bill_number}"
        ),
        subtotal=subtotal,
        tax_amount=tax_amount,
        total_amount=subtotal + tax_amount,
        currency=currency,
        status="APPROVED"
    )

    try:
        db.add(bill)
        db.flush()

        invoice.review_status = "APPROVED"
        invoice.approved_by = scope.actor
        invoice.approved_at = datetime.utcnow()
        invoice.approved_vendor_bill_id = bill.id

        db.commit()
        db.refresh(bill)

    except Exception:
        db.rollback()
        raise HTTPException(500, "Could not approve invoice and create vendor bill")

    return {
        "message": "Invoice approved and vendor bill created",
        "invoice_id": invoice.id,
        "bill_id": bill.id,
        "bill_number": bill.bill_number,
        "total_amount": str(bill.total_amount)
    }
