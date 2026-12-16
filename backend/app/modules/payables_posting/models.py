from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Integer, Numeric, String, Text

from app.database import Base


class BillPostingRequest(Base):
    """Maker-checker for booking an approved vendor bill (FIN-013/014)."""
    __tablename__ = "bill_posting_requests"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    kind = Column(String(10), nullable=False)  # BILL / PAYMENT
    vendor_bill_id = Column(Integer, ForeignKey("vendor_bills.id"), index=True)
    vendor_payment_id = Column(Integer, ForeignKey("vendor_payments.id"), index=True)
    expense_account_id = Column(Integer, ForeignKey("accounts.id"))
    bank_account_id = Column(Integer, ForeignKey("accounts.id"))
    cgst = Column(Numeric(14, 2), nullable=False, default=0)
    sgst = Column(Numeric(14, 2), nullable=False, default=0)
    igst = Column(Numeric(14, 2), nullable=False, default=0)
    tds_amount = Column(Numeric(14, 2), nullable=False, default=0)
    tds_section = Column(String(40))
    cost_centre = Column(String(100))
    status = Column(String(20), nullable=False, default="PENDING_APPROVAL")  # PENDING_APPROVAL / POSTED / REJECTED / REVERSED
    notes = Column(Text)
    journal_id = Column(Integer, ForeignKey("journal_entries.id"))
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    approved_by = Column(String(150))
    approved_at = Column(DateTime)
