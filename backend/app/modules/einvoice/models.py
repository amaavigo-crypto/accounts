from datetime import datetime

from sqlalchemy import JSON, Column, DateTime, ForeignKey, Integer, String, Text

from app.database import Base


class EInvoiceAttempt(Base):
    """Every call to the IRP, kept for audit and so an UNCERTAIN result (timeout) can be reconciled."""
    __tablename__ = "einvoice_attempts"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    tax_invoice_id = Column(Integer, ForeignKey("tax_invoices.id"), nullable=False, index=True)
    action = Column(String(10), nullable=False)               # GENERATE / CANCEL / LOOKUP
    mode = Column(String(6), nullable=False)                  # MOCK / LIVE
    status = Column(String(10), nullable=False)               # OK / FAILED / UNCERTAIN
    error_code = Column(String(20))
    error_message = Column(Text)
    response = Column(JSON)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
