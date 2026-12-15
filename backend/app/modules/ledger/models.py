from datetime import datetime

from sqlalchemy import (
    CheckConstraint, Column, Date, DateTime, ForeignKey, Integer, Numeric,
    String, Text, UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.database import Base


class JournalEntry(Base):
    """Balanced double-entry journal (BK-003). Approved entries are immutable;
    corrections are made with a linked reversal."""
    __tablename__ = "journal_entries"
    __table_args__ = (
        UniqueConstraint("company_id", "idempotency_key", name="uq_journal_idempotency"),
        UniqueConstraint("company_id", "entry_number", name="uq_journal_number"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    entry_number = Column(String(40))
    entry_date = Column(Date, nullable=False, index=True)
    voucher_type = Column(String(20), nullable=False)  # Sales / Receipt / Payment / Purchase / Journal / Credit Note / Contra
    source_type = Column(String(30), nullable=False)   # MANUAL / TAX_INVOICE / RECEIPT / CREDIT_NOTE / VENDOR_BILL / VENDOR_PAYMENT / ADVANCE_APPLICATION / REVERSAL / OPENING
    source_id = Column(Integer)
    source_reference = Column(String(100))             # invoice number etc. -> Tally reference / bill name
    idempotency_key = Column(String(120), nullable=False)
    narration = Column(Text)
    currency = Column(String(3), nullable=False, default="INR")
    exchange_rate = Column(Numeric(14, 6), nullable=False, default=1)
    total_amount = Column(Numeric(16, 2), nullable=False)  # sum of debits in base currency
    status = Column(String(20), nullable=False, default="DRAFT", index=True)  # DRAFT / PENDING_APPROVAL / APPROVED / REJECTED
    sync_status = Column(String(20), nullable=False, default="NOT_QUEUED")    # NOT_QUEUED / QUEUED / SENT / VERIFIED / UNCERTAIN / FAILED / REVIEW
    reversal_of_id = Column(Integer, ForeignKey("journal_entries.id"))
    reversed_by_id = Column(Integer, ForeignKey("journal_entries.id"))
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    approved_by = Column(String(150))
    approved_at = Column(DateTime)
    rejected_reason = Column(Text)

    lines = relationship("JournalLine", back_populates="entry", cascade="all, delete-orphan",
                         order_by="JournalLine.line_no")


class JournalLine(Base):
    __tablename__ = "journal_lines"
    __table_args__ = (
        CheckConstraint("debit >= 0 AND credit >= 0", name="ck_line_non_negative"),
        CheckConstraint("(debit = 0) <> (credit = 0)", name="ck_line_one_side"),
    )

    id = Column(Integer, primary_key=True)
    entry_id = Column(Integer, ForeignKey("journal_entries.id", ondelete="CASCADE"), nullable=False, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    line_no = Column(Integer, nullable=False)
    account_id = Column(Integer, ForeignKey("accounts.id"), nullable=False, index=True)
    debit = Column(Numeric(16, 2), nullable=False, default=0)
    credit = Column(Numeric(16, 2), nullable=False, default=0)
    # Party sub-ledger (bill-wise). In Tally the line posts to the party ledger.
    party_type = Column(String(10))   # CLIENT / VENDOR
    party_id = Column(Integer)
    party_ledger_name = Column(String(200))
    bill_reference = Column(String(100))
    bill_type = Column(String(10))    # NEW / AGAINST / ADVANCE / ON_ACCOUNT
    cost_centre = Column(String(100))
    memo = Column(String(255))

    entry = relationship("JournalEntry", back_populates="lines")
    account = relationship("Account")
