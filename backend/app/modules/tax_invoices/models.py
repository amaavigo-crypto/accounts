from datetime import datetime

from sqlalchemy import (
    Column, Date, DateTime, ForeignKey, Integer, Numeric, String, Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.database import Base


class TaxInvoice(Base):
    """FIN-007 / AR-007 GST tax invoice. Immutable once ISSUED."""
    __tablename__ = "tax_invoices"
    __table_args__ = (
        UniqueConstraint("company_id", "invoice_number", name="uq_tax_invoice_number"),
        UniqueConstraint("company_id", "billing_event_key", name="uq_tax_invoice_billing_event"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False, index=True)
    proforma_id = Column(Integer, ForeignKey("proforma_invoices.id"))
    billing_event_key = Column(String(120), nullable=False)   # idempotency: one billing event -> one invoice
    invoice_number = Column(String(40))                       # assigned at issue
    invoice_date = Column(Date, nullable=False)
    due_date = Column(Date, nullable=False)
    supply_type = Column(String(20), nullable=False)          # INTRA / INTER / EXPORT_LUT / EXPORT_IGST
    place_of_supply = Column(String(2))                       # state code; 96 = other countries
    client_name = Column(String(200), nullable=False)
    client_gstin = Column(String(15))
    billing_address = Column(Text)
    currency = Column(String(3), nullable=False, default="INR")
    exchange_rate = Column(Numeric(14, 6), nullable=False, default=1)
    po_reference = Column(String(100))
    notes = Column(Text)
    taxable_total = Column(Numeric(16, 2), nullable=False, default=0)
    cgst_total = Column(Numeric(16, 2), nullable=False, default=0)
    sgst_total = Column(Numeric(16, 2), nullable=False, default=0)
    igst_total = Column(Numeric(16, 2), nullable=False, default=0)
    grand_total = Column(Numeric(16, 2), nullable=False, default=0)
    grand_total_base = Column(Numeric(16, 2), nullable=False, default=0)  # INR
    credited_taxable = Column(Numeric(16, 2), nullable=False, default=0)
    status = Column(String(20), nullable=False, default="DRAFT", index=True)  # DRAFT / PENDING_APPROVAL / APPROVED / ISSUED / CANCELLED
    irn_required = Column(String(3), nullable=False, default="NO")
    irn = Column(String(80))
    irn_ack_no = Column(String(40))
    irn_ack_date = Column(DateTime)
    signed_qr = Column(Text)
    irn_mode = Column(String(10))                             # MANUAL / IRP / MOCK
    journal_id = Column(Integer, ForeignKey("journal_entries.id"))
    ar_invoice_id = Column(Integer, ForeignKey("ar_invoices.id"))
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    submitted_at = Column(DateTime)
    approved_by = Column(String(150))
    approved_at = Column(DateTime)
    issued_by = Column(String(150))
    issued_at = Column(DateTime)
    rejected_reason = Column(Text)

    lines = relationship("TaxInvoiceLine", back_populates="invoice", cascade="all, delete-orphan", order_by="TaxInvoiceLine.line_no")


class TaxInvoiceLine(Base):
    __tablename__ = "tax_invoice_lines"

    id = Column(Integer, primary_key=True)
    invoice_id = Column(Integer, ForeignKey("tax_invoices.id", ondelete="CASCADE"), nullable=False, index=True)
    line_no = Column(Integer, nullable=False)
    service_item_id = Column(Integer, ForeignKey("service_items.id"), nullable=False)
    description = Column(String(500), nullable=False)
    sac = Column(String(10), nullable=False)
    quantity = Column(Numeric(14, 3), nullable=False)
    unit_price = Column(Numeric(14, 2), nullable=False)
    discount = Column(Numeric(14, 2), nullable=False, default=0)
    taxable_value = Column(Numeric(16, 2), nullable=False)
    gst_rule_id = Column(Integer, ForeignKey("tax_rules.id"), nullable=False)
    gst_rate = Column(Numeric(7, 4), nullable=False)
    cgst = Column(Numeric(16, 2), nullable=False, default=0)
    sgst = Column(Numeric(16, 2), nullable=False, default=0)
    igst = Column(Numeric(16, 2), nullable=False, default=0)
    line_total = Column(Numeric(16, 2), nullable=False)
    revenue_account_id = Column(Integer, ForeignKey("accounts.id"), nullable=False)
    cost_centre = Column(String(100))

    invoice = relationship("TaxInvoice", back_populates="lines")


class CreditNote(Base):
    """FIN-011 / AR-014. Linked to the original invoice; never overwrites it."""
    __tablename__ = "credit_notes"
    __table_args__ = (
        UniqueConstraint("company_id", "note_number", name="uq_credit_note_number"),
        UniqueConstraint("company_id", "idempotency_key", name="uq_credit_note_idem"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    tax_invoice_id = Column(Integer, ForeignKey("tax_invoices.id"), nullable=False, index=True)
    idempotency_key = Column(String(120), nullable=False)
    note_number = Column(String(40))
    note_date = Column(Date, nullable=False)
    reason = Column(String(40), nullable=False)   # DISCOUNT / CANCELLATION / EXCESS_BILLING / CORRECTION / REFUND
    description = Column(Text)
    taxable_value = Column(Numeric(16, 2), nullable=False)
    cgst = Column(Numeric(16, 2), nullable=False, default=0)
    sgst = Column(Numeric(16, 2), nullable=False, default=0)
    igst = Column(Numeric(16, 2), nullable=False, default=0)
    total = Column(Numeric(16, 2), nullable=False)
    status = Column(String(20), nullable=False, default="PENDING_APPROVAL")  # PENDING_APPROVAL / ISSUED / REJECTED
    journal_id = Column(Integer, ForeignKey("journal_entries.id"))
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    approved_by = Column(String(150))
    approved_at = Column(DateTime)
