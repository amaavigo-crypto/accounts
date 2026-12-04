from typing import Optional
from decimal import Decimal
from pydantic import BaseModel, EmailStr, Field


class ClientCreate(BaseModel):
    client_code: str = Field(min_length=1, max_length=50)
    legal_name: str = Field(min_length=1, max_length=200)
    trade_name: Optional[str] = None
    country: str = "India"
    overseas_registration: Optional[str] = None
    notes: Optional[str] = None
    billing_contact_name: Optional[str] = None
    billing_email: Optional[EmailStr] = None
    billing_phone: Optional[str] = None
    accounts_contact_name: Optional[str] = None
    accounts_email: Optional[EmailStr] = None
    accounts_phone: Optional[str] = None
    registered_address: Optional[str] = None
    billing_address: Optional[str] = None
    service_address: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    postal_code: Optional[str] = None
    address_country: Optional[str] = None
    currency: str = "INR"
    invoice_frequency: Optional[str] = None
    billing_cycle: Optional[str] = None
    contract_reference: Optional[str] = None
    purchase_order_required: bool = False
    gstin: Optional[str] = None
    pan: Optional[str] = None
    tax_treatment: Optional[str] = None
    place_of_supply: Optional[str] = None
    withholding_tax: Optional[str] = None
    remittance_route: Optional[str] = None
    export_classification: Optional[str] = None
    payment_terms_days: int = 30
    credit_limit: Optional[Decimal] = None


class ClientUpdate(BaseModel):
    legal_name: Optional[str] = None
    trade_name: Optional[str] = None
    country: Optional[str] = None
    overseas_registration: Optional[str] = None
    notes: Optional[str] = None
    status: Optional[str] = None
    billing_contact_name: Optional[str] = None
    billing_email: Optional[EmailStr] = None
    billing_phone: Optional[str] = None
    accounts_contact_name: Optional[str] = None
    accounts_email: Optional[EmailStr] = None
    accounts_phone: Optional[str] = None
    registered_address: Optional[str] = None
    billing_address: Optional[str] = None
    service_address: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    postal_code: Optional[str] = None
    address_country: Optional[str] = None
    currency: Optional[str] = None
    invoice_frequency: Optional[str] = None
    billing_cycle: Optional[str] = None
    contract_reference: Optional[str] = None
    purchase_order_required: Optional[bool] = None
    gstin: Optional[str] = None
    pan: Optional[str] = None
    tax_treatment: Optional[str] = None
    place_of_supply: Optional[str] = None
    withholding_tax: Optional[str] = None
    remittance_route: Optional[str] = None
    export_classification: Optional[str] = None
    payment_terms_days: Optional[int] = None
    credit_limit: Optional[float] = None


class ClientTallyMappingUpdate(BaseModel):
    tally_party_ledger: Optional[str] = None
    cost_centre: Optional[str] = None
