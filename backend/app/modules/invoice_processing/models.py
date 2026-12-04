
from datetime import datetime

from sqlalchemy import (
    Column, Integer, String, DateTime, ForeignKey,
    BigInteger, Text, JSON
)

from app.database import Base


class InvoiceDocument(Base):
    __tablename__ = "invoice_documents"

    id = Column(Integer, primary_key=True, index=True)

    tenant_id = Column(
        Integer, ForeignKey("tenants.id"), nullable=False, index=True
    )
    company_id = Column(
        Integer, ForeignKey("companies.id"), nullable=False, index=True
    )

    original_filename = Column(String(255), nullable=False)
    storage_key = Column(String(500), nullable=False, unique=True)
    content_type = Column(
        String(100), nullable=False, default="application/pdf"
    )
    file_size = Column(BigInteger, nullable=False)

    processing_status = Column(
        String(30), nullable=False, default="UPLOADED"
    )

    extracted_text = Column(Text, nullable=True)
    extracted_at = Column(DateTime, nullable=True)
    extraction_error = Column(Text, nullable=True)

    # AI structured extraction
    ai_extracted_data = Column(JSON, nullable=True)
    ai_extraction_status = Column(
        String(30), nullable=False, default="PENDING"
    )
    ai_extracted_at = Column(DateTime, nullable=True)
    ai_extraction_error = Column(Text, nullable=True)
    ai_extraction_model = Column(String(100), nullable=True)

    # Vendor matching
    matched_vendor_id = Column(
        Integer, ForeignKey("vendors.id"), nullable=True
    )
    vendor_match_status = Column(
        String(30), nullable=False, default="NOT_CHECKED"
    )
    vendor_match_method = Column(String(30), nullable=True)
    vendor_match_message = Column(Text, nullable=True)
    vendor_matched_at = Column(DateTime, nullable=True)

    # Automated processing
    automation_status = Column(
        String(30), nullable=False, default="QUEUED"
    )
    automation_error = Column(Text, nullable=True)
    processed_at = Column(DateTime, nullable=True)

    # Invoice validation
    validation_status = Column(
        String(30), nullable=False, default="NOT_CHECKED"
    )
    validation_results = Column(JSON, nullable=True)
    validation_message = Column(Text, nullable=True)

    # Accountant review
    review_status = Column(
        String(30), nullable=False, default="NOT_READY"
    )
    reviewed_data = Column(JSON, nullable=True)
    reviewed_by = Column(String(150), nullable=True)
    reviewed_at = Column(DateTime, nullable=True)

    # Approval and AP bill link
    approved_by = Column(String(150), nullable=True)
    approved_at = Column(DateTime, nullable=True)
    approved_vendor_bill_id = Column(
        Integer,
        ForeignKey("vendor_bills.id"),
        nullable=True,
        unique=True
    )

    uploaded_at = Column(
        DateTime, default=datetime.utcnow, nullable=False
    )
