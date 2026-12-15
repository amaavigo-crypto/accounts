from datetime import datetime

from sqlalchemy import (
    JSON, Boolean, Column, DateTime, ForeignKey, Integer, String, Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.database import Base

ROLES = {
    "ADMIN",             # users, masters, configuration
    "SALES",             # clients, proformas, invoice drafts
    "ACCOUNTS",          # preparer: invoices, receipts, bills, journals
    "FINANCE_REVIEWER",  # reviews and verifies
    "APPROVER",          # authorized approver (subject to approval rules)
    "CA",                # tax rules, compliance sign-off
    "AUDITOR",           # read-only
}


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False, index=True)
    email = Column(String(150), nullable=False, unique=True, index=True)
    full_name = Column(String(150), nullable=False)
    password_hash = Column(String(255), nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    roles = relationship("UserCompanyRole", back_populates="user", cascade="all, delete-orphan")


class UserCompanyRole(Base):
    __tablename__ = "user_company_roles"
    __table_args__ = (UniqueConstraint("user_id", "company_id", "role", name="uq_user_company_role"),)

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    role = Column(String(30), nullable=False)

    user = relationship("User", back_populates="roles")


class AuditEvent(Base):
    """Append-only audit trail. Never updated or deleted by the application."""
    __tablename__ = "audit_events"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, nullable=False, index=True)
    company_id = Column(Integer, nullable=True, index=True)
    user_id = Column(Integer, nullable=True)
    actor = Column(String(150), nullable=False)
    action = Column(String(60), nullable=False)
    entity_type = Column(String(60), nullable=False, index=True)
    entity_id = Column(String(60), nullable=True, index=True)
    details = Column(JSON, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)


class FinanceException(Base):
    """Global finance exception register (doc section 45)."""
    __tablename__ = "finance_exceptions"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, nullable=False, index=True)
    company_id = Column(Integer, nullable=False, index=True)
    code = Column(String(60), nullable=False, index=True)
    severity = Column(String(10), nullable=False, default="MEDIUM")  # LOW/MEDIUM/HIGH/CRITICAL
    owner_role = Column(String(30), nullable=False, default="ACCOUNTS")
    message = Column(Text, nullable=False)
    entity_type = Column(String(60))
    entity_id = Column(String(60))
    status = Column(String(20), nullable=False, default="OPEN", index=True)  # OPEN/RESOLVED/DISMISSED
    resolution_note = Column(Text)
    resolved_by = Column(String(150))
    resolved_at = Column(DateTime)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
