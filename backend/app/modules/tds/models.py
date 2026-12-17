from datetime import datetime

from sqlalchemy import Column, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint

from app.database import Base


class TdsChallan(Base):
    """Proof that deducted TDS was deposited with the government (ITNS 281)."""
    __tablename__ = "tds_challans"
    __table_args__ = (UniqueConstraint("company_id", "bsr_code", "deposit_date", "challan_serial", name="uq_tds_challan"),)

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    fy_code = Column(String(7), nullable=False)
    quarter = Column(String(2), nullable=False)
    section = Column(String(40), nullable=False)
    bsr_code = Column(String(7), nullable=False)
    challan_serial = Column(String(5), nullable=False)
    deposit_date = Column(Date, nullable=False)
    tax_amount = Column(Numeric(16, 2), nullable=False)
    interest = Column(Numeric(16, 2), nullable=False, default=0)
    late_fee = Column(Numeric(16, 2), nullable=False, default=0)
    notes = Column(Text)
    journal_id = Column(Integer, ForeignKey("journal_entries.id"))   # Dr TDS payable / penalty, Cr bank; empty until posted
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class TdsReturn(Base):
    """Filing tracker for the quarterly TDS statement (Form 26Q). The filing itself is done on TRACES / a return utility."""
    __tablename__ = "tds_returns"
    __table_args__ = (UniqueConstraint("company_id", "fy_code", "quarter", "form", name="uq_tds_return"),)

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    fy_code = Column(String(7), nullable=False)
    quarter = Column(String(2), nullable=False)
    form = Column(String(5), nullable=False, default="26Q")
    status = Column(String(10), nullable=False, default="PREPARED")     # PREPARED / FILED
    token_number = Column(String(40))
    filed_on = Column(Date)
    deducted_total = Column(Numeric(16, 2), nullable=False, default=0)
    deposited_total = Column(Numeric(16, 2), nullable=False, default=0)
    notes = Column(Text)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
