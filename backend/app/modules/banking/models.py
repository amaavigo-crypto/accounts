from datetime import datetime

from sqlalchemy import Column, Date, DateTime, ForeignKey, Integer, Numeric, String, UniqueConstraint

from app.database import Base


class BankStatementLine(Base):
    """FIN-016 bank reconciliation. Status: UNMATCHED -> SUGGESTED -> MATCHED."""
    __tablename__ = "bank_statement_lines"
    __table_args__ = (UniqueConstraint("company_id", "bank_account_id", "line_hash", name="uq_bank_line"),)

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    bank_account_id = Column(Integer, ForeignKey("accounts.id"), nullable=False, index=True)
    import_batch = Column(String(40), nullable=False)
    line_hash = Column(String(64), nullable=False)
    txn_date = Column(Date, nullable=False)
    description = Column(String(500))
    reference = Column(String(120))
    withdrawal = Column(Numeric(16, 2), nullable=False, default=0)
    deposit = Column(Numeric(16, 2), nullable=False, default=0)
    balance = Column(Numeric(16, 2))
    status = Column(String(12), nullable=False, default="UNMATCHED", index=True)
    match_method = Column(String(20))
    journal_line_id = Column(Integer, ForeignKey("journal_lines.id"), unique=True)
    matched_by = Column(String(150))
    matched_at = Column(DateTime)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
