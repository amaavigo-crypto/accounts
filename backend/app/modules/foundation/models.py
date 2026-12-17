from datetime import datetime

from sqlalchemy import (
    Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, Numeric,
    String, Text, UniqueConstraint,
)

from app.database import Base

ACCOUNT_TYPES = {"ASSET", "LIABILITY", "EQUITY", "INCOME", "EXPENSE"}

# Accounts the posting engine needs. Each company maps one account per role.
SYSTEM_ROLES = {
    "RECEIVABLE": "ASSET",
    "CUSTOMER_ADVANCE": "LIABILITY",
    "PAYABLE": "LIABILITY",
    "OUTPUT_CGST": "LIABILITY",
    "OUTPUT_SGST": "LIABILITY",
    "OUTPUT_IGST": "LIABILITY",
    "INPUT_CGST": "ASSET",
    "INPUT_SGST": "ASSET",
    "INPUT_IGST": "ASSET",
    "TDS_RECEIVABLE": "ASSET",
    "TDS_PAYABLE": "LIABILITY",
    "BANK_CHARGES": "EXPENSE",
    "FOREX_GAIN": "INCOME",
    "FOREX_LOSS": "EXPENSE",
    "ROUND_OFF": "EXPENSE",
    "SUSPENSE": "ASSET",
    "OPENING_BALANCE_EQUITY": "EQUITY",
    # Added later. Not part of the readiness check (see OPTIONAL_ROLES): a company that never uses them is still ready.
    "STATUTORY_PENALTY": "EXPENSE",
    "SALARY_EXPENSE": "EXPENSE",
    "EMPLOYER_PF_EXPENSE": "EXPENSE",
    "EMPLOYER_ESI_EXPENSE": "EXPENSE",
    "EMPLOYER_LWF_EXPENSE": "EXPENSE",
    "SALARY_PAYABLE": "LIABILITY",
    "PF_PAYABLE": "LIABILITY",
    "ESI_PAYABLE": "LIABILITY",
    "PT_PAYABLE": "LIABILITY",
    "SALARY_TDS_PAYABLE": "LIABILITY",
    "LWF_PAYABLE": "LIABILITY",
    "EMPLOYEE_RECOVERIES": "LIABILITY",
}
OPTIONAL_ROLES = {
    "STATUTORY_PENALTY", "SALARY_EXPENSE", "EMPLOYER_PF_EXPENSE", "EMPLOYER_ESI_EXPENSE", "EMPLOYER_LWF_EXPENSE",
    "SALARY_PAYABLE", "PF_PAYABLE", "ESI_PAYABLE", "PT_PAYABLE", "SALARY_TDS_PAYABLE", "LWF_PAYABLE", "EMPLOYEE_RECOVERIES",
}


class FinancialPeriod(Base):
    __tablename__ = "financial_periods"
    __table_args__ = (UniqueConstraint("company_id", "fy_code", name="uq_period_company_fy"),)

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    fy_code = Column(String(9), nullable=False)          # 2026-27
    start_date = Column(Date, nullable=False)
    end_date = Column(Date, nullable=False)
    # Entries dated on/before locked_until are frozen (monthly close).
    locked_until = Column(Date)
    status = Column(String(10), nullable=False, default="OPEN")  # OPEN / CLOSED
    locked_by = Column(String(150))
    locked_at = Column(DateTime)


class NumberSeries(Base):
    __tablename__ = "number_series"
    __table_args__ = (UniqueConstraint("company_id", "doc_type", "fy_code", name="uq_series"),)

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    doc_type = Column(String(30), nullable=False)        # TAX_INVOICE / CREDIT_NOTE / RECEIPT / JOURNAL ...
    fy_code = Column(String(9), nullable=False)
    prefix = Column(String(30), nullable=False)          # AMA-INV-2627-
    next_number = Column(Integer, nullable=False, default=1)
    padding = Column(Integer, nullable=False, default=4)


class Account(Base):
    """Chart of accounts (FIN-002 / ACC-002 / BK-001)."""
    __tablename__ = "accounts"
    __table_args__ = (
        UniqueConstraint("company_id", "code", name="uq_account_code"),
        Index("uq_account_system_role", "company_id", "system_role", unique=True,
              postgresql_where="system_role IS NOT NULL"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    code = Column(String(20), nullable=False)
    name = Column(String(150), nullable=False)
    account_type = Column(String(10), nullable=False)
    group_name = Column(String(100))                    # Tally group, e.g. Sundry Debtors
    system_role = Column(String(30))
    is_bank = Column(Boolean, nullable=False, default=False)
    tally_ledger_name = Column(String(200))
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class TaxRule(Base):
    """Effective-dated tax rule. Only APPROVED (CA-signed) rules are used."""
    __tablename__ = "tax_rules"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    tax_type = Column(String(10), nullable=False)        # GST / TDS / TCS
    code = Column(String(40), nullable=False, index=True)  # GST18, TDS_PROF_FEES ...
    description = Column(String(255))
    rate = Column(Numeric(7, 4), nullable=False)
    threshold = Column(Numeric(14, 2))
    legal_reference = Column(String(150))                # Act / section / notification
    source_url = Column(String(500))
    effective_from = Column(Date, nullable=False)
    effective_to = Column(Date)
    version = Column(Integer, nullable=False, default=1)
    status = Column(String(12), nullable=False, default="DRAFT")  # DRAFT / APPROVED / RETIRED
    created_by = Column(String(150))
    approved_by = Column(String(150))
    approved_at = Column(DateTime)


class ServiceItem(Base):
    """Service master: SAC + GST rule + revenue ledger (ACC-003)."""
    __tablename__ = "service_items"
    __table_args__ = (UniqueConstraint("company_id", "code", name="uq_service_code"),)

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    code = Column(String(30), nullable=False)
    name = Column(String(200), nullable=False)
    sac = Column(String(10), nullable=False)
    gst_rule_code = Column(String(40), nullable=False)
    revenue_account_id = Column(Integer, ForeignKey("accounts.id"), nullable=False)
    default_rate = Column(Numeric(14, 2))                # optional standard price, used to pre-fill proforma/invoice lines
    is_active = Column(Boolean, nullable=False, default=True)


class ApprovalRule(Base):
    """Approval matrix: who may approve which transaction up to which amount."""
    __tablename__ = "approval_rules"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    txn_type = Column(String(30), nullable=False)        # TAX_INVOICE / RECEIPT / JOURNAL / CREDIT_NOTE / VENDOR_BILL / VENDOR_PAYMENT / TAX_RULE
    role = Column(String(30), nullable=False)
    max_amount = Column(Numeric(14, 2))                  # null = unlimited
    notes = Column(Text)
