from datetime import datetime

from sqlalchemy import JSON, Boolean, Column, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint

from app.database import Base


class ComplianceObligation(Base):
    """FIN-020 statutory obligation. Inactive until a CA confirms applicability."""
    __tablename__ = "compliance_obligations"
    __table_args__ = (UniqueConstraint("company_id", "code", name="uq_obligation_code"),)

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    code = Column(String(40), nullable=False)
    name = Column(String(200), nullable=False)
    authority = Column(String(60))            # GSTN / Income Tax / MCA / Maharashtra
    # {"type": "MONTHLY", "day": 11, "offset_months": 1}
    # {"type": "FIXED", "dates": [[7, 31], [10, 31], [1, 31], [5, 31]]}   (month, day) each year
    schedule = Column(JSON, nullable=False)
    owner_role = Column(String(30), nullable=False, default="ACCOUNTS")
    requires_payment = Column(Boolean, nullable=False, default=False)
    source_url = Column(String(500))
    notes = Column(Text)
    applicable = Column(Boolean, nullable=False, default=False)
    confirmed_by = Column(String(150))
    confirmed_at = Column(DateTime)


class ComplianceTask(Base):
    __tablename__ = "compliance_tasks"
    __table_args__ = (UniqueConstraint("obligation_id", "due_date", name="uq_task_obligation_due"),)

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    obligation_id = Column(Integer, ForeignKey("compliance_obligations.id"), nullable=False, index=True)
    period_label = Column(String(30), nullable=False)
    original_due_date = Column(Date, nullable=False)
    due_date = Column(Date, nullable=False, index=True)   # revised if an extension is notified
    extension_reference = Column(String(200))
    status = Column(String(20), nullable=False, default="NOT_STARTED", index=True)
    # NOT_STARTED / PREPARATION / REVIEW / FILED / PAID / CLOSED
    filing_reference = Column(String(100))    # ARN / SRN / acknowledgement
    payment_reference = Column(String(100))   # challan / CIN
    evidence_note = Column(Text)
    last_reminder_stage = Column(Integer)     # days-before of last reminder sent
    closed_by = Column(String(150))
    closed_at = Column(DateTime)
