from datetime import datetime

from sqlalchemy import BigInteger, Column, DateTime, ForeignKey, Integer, JSON, String, Text, UniqueConstraint

from app.database import Base


class InvoiceDocument(Base):
    """An uploaded vendor invoice (PDF or image). Read by rules + OCR, never by AI.
    A person reviews the extracted fields and saves them as a vendor bill."""
    __tablename__ = "invoice_documents"

    id = Column(Integer, primary_key=True, index=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)

    original_filename = Column(String(255), nullable=False)
    storage_key = Column(String(500), nullable=False, unique=True)
    content_type = Column(String(100), nullable=False, default="application/pdf")
    file_size = Column(BigInteger, nullable=False)
    file_hash = Column(String(64), index=True)
    page_count = Column(Integer)
    uploaded_by = Column(String(150))

    # Text extraction: TEXT (embedded PDF text), OCR (Tesseract), MIXED, NONE
    processing_status = Column(String(30), nullable=False, default="UPLOADED")
    extraction_method = Column(String(10))
    ocr_page_count = Column(Integer, default=0)
    extracted_text = Column(Text)            # masked text only
    page_words = Column(JSON)                # [{n, method, words:[{t, b:[x0,y0,x1,y1]}]}]  (server-side only)
    sensitive_boxes = Column(JSON)           # [{page, box, kind}] drawn black on masked previews
    extracted_at = Column(DateTime)
    extraction_error = Column(Text)

    # Rule-based field extraction
    extracted_fields = Column(JSON)          # {field: {value, confidence, source, page, note}}
    template_id = Column(Integer, ForeignKey("invoice_vendor_templates.id"))

    # Vendor matching
    matched_vendor_id = Column(Integer, ForeignKey("vendors.id"))
    vendor_match_status = Column(String(30), nullable=False, default="NOT_CHECKED")
    vendor_match_method = Column(String(30))
    vendor_match_message = Column(Text)
    vendor_matched_at = Column(DateTime)

    # Queue: QUEUED -> PROCESSING -> READY | FAILED
    automation_status = Column(String(30), nullable=False, default="QUEUED")
    automation_error = Column(Text)
    processing_started_at = Column(DateTime)
    processed_at = Column(DateTime)

    validation_status = Column(String(30), nullable=False, default="NOT_CHECKED")
    validation_results = Column(JSON)
    validation_message = Column(Text)

    # Review: PENDING -> BILL_CREATED | DISCARDED
    review_status = Column(String(30), nullable=False, default="PENDING")
    reviewed_data = Column(JSON)
    reviewed_by = Column(String(150))
    reviewed_at = Column(DateTime)
    discard_reason = Column(Text)

    approved_by = Column(String(150))
    approved_at = Column(DateTime)
    approved_vendor_bill_id = Column(Integer, ForeignKey("vendor_bills.id"), unique=True)

    uploaded_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class InvoiceVendorTemplate(Base):
    """Where a given vendor prints each field (zone OCR). Built from boxes a user draws
    and from positions learned when a reviewed invoice is saved."""
    __tablename__ = "invoice_vendor_templates"
    __table_args__ = (UniqueConstraint("company_id", "vendor_id", name="uq_invoice_template_vendor"),)

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    vendor_id = Column(Integer, ForeignKey("vendors.id"), nullable=False)
    zones = Column(JSON, nullable=False, default=dict)   # {field: {page: "first"|"last"|int, box: [..], source: "drawn"|"learned"}}
    times_used = Column(Integer, nullable=False, default=0)
    updated_by = Column(String(150))
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
