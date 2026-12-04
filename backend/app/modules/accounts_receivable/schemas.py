from datetime import date
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, Field, ConfigDict


class ARInvoiceCreate(BaseModel):
    client_id: int
    source_system: Literal["MANUAL", "TALLY", "FIN007"] = "MANUAL"
    source_reference: Optional[str] = Field(default=None, max_length=150)
    invoice_number: str = Field(min_length=1, max_length=100)
    invoice_date: date
    due_date: date
    currency: str = Field(default="INR", min_length=3, max_length=3)
    invoice_amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    notes: Optional[str] = None


class ARInvoiceResponse(BaseModel):
    id: int
    client_id: int
    client_name: str
    source_system: str
    source_reference: Optional[str]
    invoice_number: str
    invoice_date: date
    due_date: date
    currency: str
    invoice_amount: Decimal
    amount_received: Decimal
    outstanding_amount: Decimal
    status: str
    notes: Optional[str]

    model_config = ConfigDict(from_attributes=True)
