from datetime import datetime

from sqlalchemy import Column, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import relationship

from app.database import Base


class Receipt(Base):
    """FIN-010 / AR-012. Bank credit + client TDS + bank charges settle invoices;
    any remainder is held as a customer advance (never as revenue)."""
    __tablename__ = "receipts"
    __table_args__ = (
        UniqueConstraint("company_id", "bank_reference", name="uq_receipt_bank_ref"),
        UniqueConstraint("company_id", "idempotency_key", name="uq_receipt_idem"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False, index=True)
    idempotency_key = Column(String(120), nullable=False)
    receipt_number = Column(String(40))
    receipt_date = Column(Date, nullable=False)
    bank_account_id = Column(Integer, ForeignKey("accounts.id"), nullable=False)
    bank_reference = Column(String(100), nullable=False)   # UTR / cheque no.
    amount_received = Column(Numeric(16, 2), nullable=False)  # actual bank credit
    tds_amount = Column(Numeric(16, 2), nullable=False, default=0)
    tds_section = Column(String(40))
    bank_charges = Column(Numeric(16, 2), nullable=False, default=0)
    gross_amount = Column(Numeric(16, 2), nullable=False)   # received + tds + charges
    allocated_amount = Column(Numeric(16, 2), nullable=False, default=0)
    advance_amount = Column(Numeric(16, 2), nullable=False, default=0)
    advance_applied = Column(Numeric(16, 2), nullable=False, default=0)
    status = Column(String(20), nullable=False, default="PENDING_APPROVAL", index=True)  # PENDING_APPROVAL / APPROVED / REJECTED
    notes = Column(Text)
    journal_id = Column(Integer, ForeignKey("journal_entries.id"))
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    approved_by = Column(String(150))
    approved_at = Column(DateTime)

    allocations = relationship("ReceiptAllocation", back_populates="receipt", cascade="all, delete-orphan")


class ReceiptAllocation(Base):
    __tablename__ = "receipt_allocations"

    id = Column(Integer, primary_key=True)
    receipt_id = Column(Integer, ForeignKey("receipts.id", ondelete="CASCADE"), nullable=False, index=True)
    ar_invoice_id = Column(Integer, ForeignKey("ar_invoices.id"), nullable=False, index=True)
    amount = Column(Numeric(16, 2), nullable=False)

    receipt = relationship("Receipt", back_populates="allocations")


class AdvanceApplication(Base):
    """Applies a held customer advance to an invoice later (AR-006)."""
    __tablename__ = "advance_applications"
    __table_args__ = (UniqueConstraint("company_id", "idempotency_key", name="uq_adv_app_idem"),)

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    receipt_id = Column(Integer, ForeignKey("receipts.id"), nullable=False, index=True)
    ar_invoice_id = Column(Integer, ForeignKey("ar_invoices.id"), nullable=False)
    amount = Column(Numeric(16, 2), nullable=False)
    application_date = Column(Date, nullable=False)
    idempotency_key = Column(String(120), nullable=False)
    journal_id = Column(Integer, ForeignKey("journal_entries.id"))
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
