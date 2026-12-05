from datetime import datetime
from sqlalchemy import (
    Column, Integer, String, Date, DateTime, ForeignKey, Numeric,
    Text, UniqueConstraint, CheckConstraint
)
from sqlalchemy.orm import relationship

from app.database import Base


class ARInvoice(Base):
    __tablename__ = "ar_invoices"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "company_id", "client_id", "invoice_number",
            name="uq_ar_invoice_number_per_client"
        ),
        UniqueConstraint(
            "tenant_id", "company_id", "source_system", "source_reference",
            name="uq_ar_source_reference"
        ),
        CheckConstraint("invoice_amount > 0", name="ck_ar_invoice_amount_positive"),
        CheckConstraint("amount_received >= 0", name="ck_ar_amount_received_nonnegative"),
        CheckConstraint("outstanding_amount >= 0", name="ck_ar_outstanding_nonnegative"),
    )

    id = Column(Integer, primary_key=True, index=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False, index=True)

    # FIN007 and Tally are future sources. MANUAL is for initial testing/import.
    source_system = Column(String(20), nullable=False, default="MANUAL")
    source_reference = Column(String(150))
    invoice_number = Column(String(100), nullable=False)
    invoice_date = Column(Date, nullable=False)
    due_date = Column(Date, nullable=False)
    currency = Column(String(3), nullable=False, default="INR")

    # Snapshot protects historical invoice recipient details from later client edits.
    client_name = Column(String(200), nullable=False)
    invoice_amount = Column(Numeric(14, 2), nullable=False)
    amount_received = Column(Numeric(14, 2), nullable=False, default=0)
    outstanding_amount = Column(Numeric(14, 2), nullable=False)
    status = Column(String(30), nullable=False, default="OPEN", index=True)
    notes = Column(Text)

    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    client = relationship("Client")

class ARReminderLog(Base):
    __tablename__ = "ar_reminder_logs"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "company_id", "invoice_id", "reminder_stage",
            name="uq_ar_reminder_stage_per_invoice"
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    invoice_id = Column(Integer, ForeignKey("ar_invoices.id"), nullable=False, index=True)

    reminder_stage = Column(String(30), nullable=False)
    scheduled_for = Column(Date, nullable=False)
    recipient_email = Column(String(150))
    subject = Column(String(255), nullable=False)
    message = Column(Text, nullable=False)
    status = Column(String(30), nullable=False, default="DRAFT", index=True)
    approved_by = Column(String(150))
    approved_at = Column(DateTime)
    rejected_by = Column(String(150))
    rejected_at = Column(DateTime)
    rejection_reason = Column(Text)
    sent_at = Column(DateTime)
    send_error = Column(Text)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

