from datetime import datetime

from sqlalchemy import Column, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import relationship

from app.database import Base


class Budget(Base):
    """FIN-029 Planned spend/income per account per month for a financial year."""
    __tablename__ = "budgets"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    fy_code = Column(String(7), nullable=False)
    name = Column(String(200), nullable=False)
    status = Column(String(12), nullable=False, default="DRAFT")    # DRAFT / APPROVED / SUPERSEDED
    notes = Column(Text)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    approved_by = Column(String(150))
    approved_at = Column(DateTime)

    lines = relationship("BudgetLine", back_populates="budget", cascade="all, delete-orphan")


class BudgetLine(Base):
    __tablename__ = "budget_lines"
    __table_args__ = (UniqueConstraint("budget_id", "account_id", "month_start", name="uq_budget_line"),)

    id = Column(Integer, primary_key=True)
    budget_id = Column(Integer, ForeignKey("budgets.id", ondelete="CASCADE"), nullable=False, index=True)
    account_id = Column(Integer, ForeignKey("accounts.id"), nullable=False)
    month_start = Column(Date, nullable=False)
    amount = Column(Numeric(16, 2), nullable=False)

    budget = relationship("Budget", back_populates="lines")
