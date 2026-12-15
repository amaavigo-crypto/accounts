from datetime import date
from decimal import Decimal
from typing import Optional
from pydantic import BaseModel, Field, ConfigDict


class ProformaLineCreate(BaseModel):
    description: str = Field(min_length=1, max_length=500)
    quantity: Decimal = Field(gt=0)
    unit_price: Decimal = Field(ge=0)
    discount_amount: Decimal = Field(default=Decimal("0"), ge=0)
    tax_rate: Decimal = Field(default=Decimal("0"), ge=0, le=100)


class ProformaCreate(BaseModel):
    client_id: int
    issue_date: date
    valid_until: Optional[date] = None
    currency: Optional[str] = Field(default=None, min_length=3, max_length=3)
    reference: Optional[str] = None
    payment_terms: Optional[str] = None
    notes: Optional[str] = None
    lines: list[ProformaLineCreate] = Field(min_length=1)


class ProformaStatusUpdate(BaseModel):
    status: str
    action_by: str = Field(default="", max_length=150)  # ignored: actor comes from the login
    reason: Optional[str] = Field(default=None, max_length=2000)
