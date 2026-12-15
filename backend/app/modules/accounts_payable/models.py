
from sqlalchemy import (
    Column, Integer, String, Date, DateTime, ForeignKey,
    Numeric, Text, UniqueConstraint
)
from sqlalchemy.orm import relationship
from datetime import datetime

from app.database import Base

class VendorBill(Base):
    __tablename__ = "vendor_bills"
    __table_args__ = (
        UniqueConstraint(
            "company_id", "vendor_id", "bill_number",
            name="uq_vendor_bill_number"
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)
    vendor_id = Column(Integer, ForeignKey("vendors.id"), nullable=False)

    bill_number = Column(String(100), nullable=False)
    bill_date = Column(Date, nullable=False)
    due_date = Column(Date, nullable=False)

    description = Column(Text)
    subtotal = Column(Numeric(14, 2), nullable=False)
    tax_amount = Column(Numeric(14, 2), default=0)
    total_amount = Column(Numeric(14, 2), nullable=False)

    currency = Column(String(3), default="INR")
    status = Column(String(30), default="APPROVED")
    tds_amount = Column(Numeric(14, 2), nullable=False, default=0)
    journal_id = Column(Integer, ForeignKey("journal_entries.id"))
    created_at = Column(DateTime, default=datetime.utcnow)

    vendor = relationship("Vendor")
    payments = relationship(
        "VendorPayment",
        back_populates="bill",
        cascade="all, delete-orphan"
    )


class VendorPayment(Base):
    __tablename__ = "vendor_payments"

    id = Column(Integer, primary_key=True, index=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)
    bill_id = Column(Integer, ForeignKey("vendor_bills.id"), nullable=False)

    amount = Column(Numeric(14, 2), nullable=False)
    payment_date = Column(Date, nullable=False)
    payment_method = Column(String(50))
    reference = Column(String(100))
    notes = Column(Text)
    journal_id = Column(Integer, ForeignKey("journal_entries.id"))

    created_at = Column(DateTime, default=datetime.utcnow)

    bill = relationship("VendorBill", back_populates="payments")
