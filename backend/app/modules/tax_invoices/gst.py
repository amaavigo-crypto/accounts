"""GST determination. Rates come only from CA-approved, effective-dated rules."""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from fastapi import HTTPException

from app.core.money import ZERO, money

OVERSEAS_POS = "96"


@dataclass
class SupplyDecision:
    supply_type: str        # INTRA / INTER / EXPORT_LUT / EXPORT_IGST
    place_of_supply: str


def decide_supply(company, client, invoice_date: date) -> SupplyDecision:
    if not company.state_code:
        raise HTTPException(status_code=422, detail="Company state code not configured")
    tax = client.tax_profile
    overseas = (client.country or "India").strip().lower() not in {"india", "in"}
    if overseas:
        classification = (tax.export_classification or "").upper() if tax else ""
        if classification != "EXPORT_OF_SERVICE":
            raise HTTPException(
                status_code=422,
                detail="Overseas client but export classification is not confirmed. A foreign client alone does not "
                       "make a zero-rated export; set tax profile export_classification=EXPORT_OF_SERVICE after CA review.",
            )
        lut_ok = bool(company.lut_number and company.lut_valid_from and company.lut_valid_to
                      and company.lut_valid_from <= invoice_date <= company.lut_valid_to)
        return SupplyDecision("EXPORT_LUT" if lut_ok else "EXPORT_IGST", OVERSEAS_POS)
    state = None
    if tax and tax.gstin:
        state = tax.gstin[:2]
    elif tax and tax.place_of_supply and tax.place_of_supply.strip()[:2].isdigit():
        state = tax.place_of_supply.strip()[:2]
    if not state:
        raise HTTPException(status_code=422, detail="Client place of supply unknown: add GSTIN or a 2-digit state code in place_of_supply")
    return SupplyDecision("INTRA" if state == company.state_code else "INTER", state)


def split_tax(taxable: Decimal, rate: Decimal, supply_type: str) -> tuple[Decimal, Decimal, Decimal]:
    """Returns (cgst, sgst, igst) for one line."""
    if supply_type == "EXPORT_LUT":
        return ZERO, ZERO, ZERO
    if supply_type == "INTRA":
        half = money(taxable * rate / Decimal("200"))
        return half, half, ZERO
    return ZERO, ZERO, money(taxable * rate / Decimal("100"))
