from datetime import date
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, Field


class CompanyUpdate(BaseModel):
    name: Optional[str] = None
    code: Optional[str] = Field(default=None, max_length=10)
    legal_name: Optional[str] = None
    entity_type: Optional[Literal["LLP", "PVT_LTD", "OTHER"]] = None
    gstin: Optional[str] = Field(default=None, max_length=15)
    pan: Optional[str] = Field(default=None, max_length=10)
    tan: Optional[str] = Field(default=None, max_length=10)
    cin_llpin: Optional[str] = None
    state_code: Optional[str] = Field(default=None, min_length=2, max_length=2)
    registered_address: Optional[str] = None
    city: Optional[str] = Field(default=None, max_length=100)
    pincode: Optional[str] = Field(default=None, pattern=r"^\d{6}$")
    einvoice_applicable: Optional[bool] = None
    lut_number: Optional[str] = None
    lut_valid_from: Optional[date] = None
    lut_valid_to: Optional[date] = None
    tally_company_name: Optional[str] = None
    solo_approval: Optional[bool] = None


class PeriodCreate(BaseModel):
    start_year: int = Field(ge=2000, le=2100)  # 2026 -> FY 2026-27


class PeriodLock(BaseModel):
    locked_until: date


class AccountCreate(BaseModel):
    code: str = Field(min_length=1, max_length=20)
    name: str = Field(min_length=1, max_length=150)
    account_type: Literal["ASSET", "LIABILITY", "EQUITY", "INCOME", "EXPENSE"]
    group_name: Optional[str] = None
    system_role: Optional[str] = None
    is_bank: bool = False
    tally_ledger_name: Optional[str] = None


class AccountUpdate(BaseModel):
    name: Optional[str] = None
    group_name: Optional[str] = None
    tally_ledger_name: Optional[str] = None
    is_active: Optional[bool] = None


class TaxRuleCreate(BaseModel):
    tax_type: Literal["GST", "TDS", "TCS"]
    code: str = Field(min_length=1, max_length=40)
    description: Optional[str] = None
    rate: Decimal = Field(ge=0, le=100)
    threshold: Optional[Decimal] = None
    legal_reference: Optional[str] = None
    source_url: Optional[str] = None
    effective_from: date
    effective_to: Optional[date] = None


class ServiceItemCreate(BaseModel):
    code: str = Field(min_length=1, max_length=30)
    name: str = Field(min_length=1, max_length=200)
    sac: str = Field(min_length=4, max_length=10)
    gst_rule_code: str
    revenue_account_id: int
    default_rate: Optional[Decimal] = Field(default=None, ge=0)


class ServiceItemUpdate(BaseModel):
    name: Optional[str] = None
    sac: Optional[str] = None
    gst_rule_code: Optional[str] = None
    revenue_account_id: Optional[int] = None
    default_rate: Optional[Decimal] = Field(default=None, ge=0)
    is_active: Optional[bool] = None


class ApprovalRuleCreate(BaseModel):
    txn_type: Literal["TAX_INVOICE", "CREDIT_NOTE", "RECEIPT", "JOURNAL", "VENDOR_BILL", "VENDOR_PAYMENT", "ADVANCE_APPLICATION"]
    role: str
    max_amount: Optional[Decimal] = None
    notes: Optional[str] = None


class SeriesUpdate(BaseModel):
    prefix: str = Field(min_length=1, max_length=30)
    padding: int = Field(ge=1, le=8)
