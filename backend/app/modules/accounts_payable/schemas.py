
from datetime import date
from decimal import Decimal
from pydantic import BaseModel, ConfigDict, Field, EmailStr
from typing import Optional

class BillCreate(BaseModel):
    vendor_id: int
    bill_number: str
    bill_date: date
    due_date: date
    description: str | None = None
    subtotal: Decimal = Field(gt=0)
    tax_amount: Decimal = Field(default=Decimal("0"), ge=0)


class PaymentCreate(BaseModel):
    amount: Decimal = Field(gt=0)
    payment_date: date
    payment_method: str = "Bank Transfer"
    reference: str | None = None
    notes: str | None = None
    bank_account_id: int | None = None   # if given and the bill is in the books, the payment is sent for posting approval at once


class BillResponse(BaseModel):
    id: int
    vendor_id: int
    bill_number: str
    bill_date: date
    due_date: date
    subtotal: Decimal
    tax_amount: Decimal
    total_amount: Decimal
    status: str

    model_config = ConfigDict(from_attributes=True)


class BillUpdate(BaseModel):
    vendor_id: Optional[int] = None
    bill_number: Optional[str] = None
    bill_date: Optional[date] = None
    due_date: Optional[date] = None
    description: Optional[str] = None
    subtotal: Optional[Decimal] = Field(default=None, gt=0)
    tax_amount: Optional[Decimal] = Field(default=None, ge=0)