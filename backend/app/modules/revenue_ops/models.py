from datetime import datetime

from sqlalchemy import (
    JSON, Column, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.database import Base


class Contract(Base):
    """FIN-020 Contract or one-off sales order, with a billing schedule (milestones)."""
    __tablename__ = "contracts"
    __table_args__ = (UniqueConstraint("company_id", "contract_no", name="uq_contract_no"),)

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False, index=True)
    kind = Column(String(10), nullable=False, default="CONTRACT")      # CONTRACT / ORDER
    contract_no = Column(String(40), nullable=False)
    title = Column(String(200), nullable=False)
    start_date = Column(Date, nullable=False)
    end_date = Column(Date)
    currency = Column(String(3), nullable=False, default="INR")
    value_cap = Column(Numeric(16, 2))                                  # optional ceiling for the schedule
    po_reference = Column(String(100))
    notes = Column(Text)
    status = Column(String(15), nullable=False, default="DRAFT", index=True)  # DRAFT / ACTIVE / COMPLETED / TERMINATED
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    activated_by = Column(String(150))
    activated_at = Column(DateTime)
    terminated_reason = Column(Text)

    milestones = relationship("ContractMilestone", back_populates="contract", cascade="all, delete-orphan",
                              order_by="ContractMilestone.seq")


class ContractMilestone(Base):
    __tablename__ = "contract_milestones"

    id = Column(Integer, primary_key=True)
    contract_id = Column(Integer, ForeignKey("contracts.id", ondelete="CASCADE"), nullable=False, index=True)
    seq = Column(Integer, nullable=False)
    description = Column(String(300), nullable=False)
    service_item_id = Column(Integer, ForeignKey("service_items.id"), nullable=False)
    quantity = Column(Numeric(14, 3), nullable=False, default=1)
    unit_price = Column(Numeric(14, 2), nullable=False)
    bill_on = Column(Date, nullable=False)
    status = Column(String(12), nullable=False, default="PLANNED")      # PLANNED / BILLED / CANCELLED
    tax_invoice_id = Column(Integer, ForeignKey("tax_invoices.id"))

    contract = relationship("Contract", back_populates="milestones")


class RecurringPlan(Base):
    """FIN-021 Recurring billing: creates DRAFT tax invoices on schedule. A person still approves them."""
    __tablename__ = "recurring_plans"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False, index=True)
    contract_id = Column(Integer, ForeignKey("contracts.id"))
    name = Column(String(200), nullable=False)
    frequency = Column(String(12), nullable=False)                      # MONTHLY / QUARTERLY / HALF_YEARLY / YEARLY
    day_of_month = Column(Integer, nullable=False, default=1)           # 1..28
    start_date = Column(Date, nullable=False)
    end_date = Column(Date)
    next_run_date = Column(Date, nullable=False, index=True)
    currency = Column(String(3), nullable=False, default="INR")
    lines = Column(JSON, nullable=False)                                # [{service_item_id, description, quantity, unit_price, discount}]
    po_reference = Column(String(100))
    status = Column(String(10), nullable=False, default="ACTIVE", index=True)  # ACTIVE / PAUSED / ENDED
    runs = Column(Integer, nullable=False, default=0)
    last_run_date = Column(Date)
    last_error = Column(Text)
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
