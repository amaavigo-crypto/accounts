
from pydantic import BaseModel, EmailStr, Field
from typing import Optional


class VendorCreate(BaseModel):
    name: str
    email: Optional[EmailStr] = None
    phone: Optional[str] = None
    gstin: Optional[str] = None
    pan: Optional[str] = Field(default=None, pattern=r"^[A-Z]{5}[0-9]{4}[A-Z]$")
    state_code: Optional[str] = Field(default=None, pattern=r"^\d{2}$")
    tally_ledger_name: Optional[str] = Field(default=None, max_length=200)


class VendorUpdate(BaseModel):
    name: Optional[str] = None
    email: Optional[EmailStr] = None
    phone: Optional[str] = None
    gstin: Optional[str] = None
    pan: Optional[str] = Field(default=None, pattern=r"^[A-Z]{5}[0-9]{4}[A-Z]$")
    state_code: Optional[str] = Field(default=None, pattern=r"^\d{2}$")
    tally_ledger_name: Optional[str] = Field(default=None, max_length=200)
