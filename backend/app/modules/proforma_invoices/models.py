from datetime import datetime, date
from sqlalchemy import Column, Integer, String, Date, DateTime, ForeignKey, Numeric, Text, UniqueConstraint
from sqlalchemy.orm import relationship
from app.database import Base


class ProformaInvoice(Base):
    __tablename__ = "proforma_invoices"
    __table_args__ = (
        UniqueConstraint("tenant_id", "company_id", "invoice_number", name="uq_proforma_number_per_company"),
    )

    id = Column(Integer, primary_key=True, index=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False, index=True)

    invoice_number = Column(String(50), nullable=False)
    issue_date = Column(Date, nullable=False, default=date.today)
    valid_until = Column(Date, nullable=True)
    currency = Column(String(3), nullable=False, default="INR")
    reference = Column(String(200))
    payment_terms = Column(String(200))
    notes = Column(Text)

    # Snapshot fields preserve the recipient details used when this document was created.
    client_name = Column(String(200), nullable=False)
    billing_address = Column(Text)
    billing_email = Column(String(150))
    client_gstin = Column(String(20))

    subtotal = Column(Numeric(14, 2), nullable=False, default=0)
    discount_total = Column(Numeric(14, 2), nullable=False, default=0)
    estimated_tax_total = Column(Numeric(14, 2), nullable=False, default=0)
    total_amount = Column(Numeric(14, 2), nullable=False, default=0)
    status = Column(String(30), nullable=False, default="DRAFT", index=True)
    submitted_by = Column(String(150))
    submitted_at = Column(DateTime)
    approved_by = Column(String(150))
    approved_at = Column(DateTime)
    rejected_by = Column(String(150))
    rejected_at = Column(DateTime)
    rejection_reason = Column(Text)
    issued_by = Column(String(150))
    issued_at = Column(DateTime)

    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    client = relationship("Client")
    lines = relationship("ProformaInvoiceLine", back_populates="invoice", cascade="all, delete-orphan", order_by="ProformaInvoiceLine.id")


class ProformaInvoiceLine(Base):
    __tablename__ = "proforma_invoice_lines"

    id = Column(Integer, primary_key=True, index=True)
    invoice_id = Column(Integer, ForeignKey("proforma_invoices.id", ondelete="CASCADE"), nullable=False, index=True)
    service_item_id = Column(Integer, ForeignKey("service_items.id"), nullable=True)
    sac = Column(String(10))
    gst_rule_code = Column(String(40))
    description = Column(String(500), nullable=False)
    quantity = Column(Numeric(14, 3), nullable=False)
    unit_price = Column(Numeric(14, 2), nullable=False)
    discount_amount = Column(Numeric(14, 2), nullable=False, default=0)
    tax_rate = Column(Numeric(7, 3), nullable=False, default=0)
    tax_amount = Column(Numeric(14, 2), nullable=False, default=0)
    line_total = Column(Numeric(14, 2), nullable=False)

    invoice = relationship("ProformaInvoice", back_populates="lines")
