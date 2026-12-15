from datetime import date, datetime
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, Field


class LineIn(BaseModel):
    service_item_id: int
    description: Optional[str] = None
    quantity: Decimal = Field(gt=0)
    unit_price: Decimal = Field(ge=0)
    discount: Decimal = Field(default=Decimal("0"), ge=0)
    cost_centre: Optional[str] = None


class TaxInvoiceCreate(BaseModel):
    client_id: int
    billing_event_key: str = Field(min_length=3, max_length=120)
    invoice_date: date
    due_date: Optional[date] = None
    currency: str = Field(default="INR", min_length=3, max_length=3)
    exchange_rate: Decimal = Field(default=Decimal("1"), gt=0)
    proforma_id: Optional[int] = None
    po_reference: Optional[str] = None
    notes: Optional[str] = None
    lines: list[LineIn] = Field(min_length=1)


class RejectIn(BaseModel):
    reason: str = Field(min_length=3)


class IrnIn(BaseModel):
    irn: str = Field(min_length=10, max_length=80)
    ack_no: str
    ack_date: datetime
    signed_qr: Optional[str] = None


class CreditNoteCreate(BaseModel):
    note_date: date
    reason: Literal["DISCOUNT", "CANCELLATION", "EXCESS_BILLING", "CORRECTION", "REFUND"]
    description: Optional[str] = None
    taxable_value: Decimal = Field(gt=0)
    idempotency_key: str = Field(min_length=3, max_length=120)
