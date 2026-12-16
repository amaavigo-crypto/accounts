"""Builds the e-invoice (IRN) request JSON, schema version 1.1, from a tax invoice.
Returns (payload, problems). Problems are missing or invalid details that the IRP would reject."""
import re
from datetime import date
from decimal import Decimal

from app.core.money import money

UNIT = "OTH"


def _b(inv, amount) -> Decimal:
    return money(Decimal(amount) * Decimal(inv.exchange_rate))


def fy_of(d: date) -> str:
    y = d.year if d.month >= 4 else d.year - 1
    return f"{y}-{str(y + 1)[-2:]}"


def _fmt(d: date) -> str:
    return d.strftime("%d/%m/%Y")


def build_payload(company, client, inv) -> tuple[dict, list[str]]:
    problems: list[str] = []
    export = inv.supply_type.startswith("EXPORT")
    bp, tp = (client.billing_profile if client else None), (client.tax_profile if client else None)

    if not company.gstin:
        problems.append("Company GSTIN is not set (Setup → Company)")
    if not company.state_code:
        problems.append("Company GST state code is not set")
    if not (company.registered_address or "").strip():
        problems.append("Company registered address is not set")
    if not (company.city or "").strip():
        problems.append("Company city is not set (Setup → Company)")
    if not re.fullmatch(r"\d{6}", company.pincode or ""):
        problems.append("Company 6-digit PIN code is not set (Setup → Company)")
    if not inv.invoice_number:
        problems.append("Invoice number is not assigned yet")
    elif len(inv.invoice_number) > 16:
        problems.append(f"Invoice number {inv.invoice_number} is longer than 16 characters, which the IRP rejects. Shorten the prefix of the number series.")
    elif not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9/-]*", inv.invoice_number):
        problems.append("Invoice number may only contain letters, digits, '/' and '-'")

    if export:
        buyer = {"Gstin": "URP", "LglNm": inv.client_name, "Pos": "96", "Addr1": (inv.billing_address or "Overseas")[:100],
                 "Loc": ((bp.city if bp else None) or "Overseas")[:50], "Pin": 999999, "Stcd": "96"}
    else:
        gstin = (inv.client_gstin or "").upper()
        if not gstin:
            problems.append("Client has no GSTIN: B2C invoices do not need an e-invoice")
        pin = (bp.postal_code if bp else None) or ""
        if not re.fullmatch(r"\d{6}", pin):
            problems.append("Client billing PIN code is missing or not 6 digits (Client Management)")
        if not ((bp.city if bp else None) or "").strip():
            problems.append("Client billing city is missing")
        if not (inv.billing_address or "").strip():
            problems.append("Client billing address is missing")
        buyer = {"Gstin": gstin, "LglNm": inv.client_name, "Pos": inv.place_of_supply or gstin[:2], "Addr1": (inv.billing_address or "")[:100],
                 "Loc": ((bp.city if bp else "") or "")[:50], "Pin": int(pin) if pin.isdigit() else 0, "Stcd": gstin[:2]}

    items, ass_sum, cg_sum, sg_sum, ig_sum, val_sum = [], Decimal("0"), Decimal("0"), Decimal("0"), Decimal("0"), Decimal("0")
    for l in inv.lines:
        disc, ass = _b(inv, l.discount), _b(inv, l.taxable_value)
        cg, sg, ig = _b(inv, l.cgst), _b(inv, l.sgst), _b(inv, l.igst)
        tot = ass + disc
        qty = Decimal(l.quantity)
        item_val = ass + cg + sg + ig
        items.append({"SlNo": str(l.line_no), "PrdDesc": l.description[:300], "IsServc": "Y", "HsnCd": l.sac, "Qty": float(qty), "Unit": UNIT,
                      "UnitPrice": float((tot / qty).quantize(Decimal("0.001"))), "TotAmt": float(tot), "Discount": float(disc),
                      "AssAmt": float(ass), "GstRt": float(l.gst_rate), "IgstAmt": float(ig), "CgstAmt": float(cg), "SgstAmt": float(sg),
                      "CesRt": 0, "CesAmt": 0, "TotItemVal": float(item_val)})
        ass_sum += ass; cg_sum += cg; sg_sum += sg; ig_sum += ig; val_sum += item_val
    total = money(inv.grand_total_base)
    rnd = total - val_sum
    if abs(rnd) > Decimal("1.00"):
        problems.append(f"Line values add up to {val_sum} but the invoice total is {total}; the IRP allows a difference of at most 1.00")
    payload = {
        "Version": "1.1",
        "TranDtls": {"TaxSch": "GST", "SupTyp": "EXPWOP" if inv.supply_type == "EXPORT_LUT" else "EXPWP" if export else "B2B",
                     "RegRev": "N", "IgstOnIntra": "N"},
        "DocDtls": {"Typ": "INV", "No": inv.invoice_number, "Dt": _fmt(inv.invoice_date)},
        "SellerDtls": {"Gstin": (company.gstin or "").upper(), "LglNm": company.legal_name or company.name,
                       "Addr1": (company.registered_address or "")[:100], "Loc": (company.city or "")[:50],
                       "Pin": int(company.pincode) if (company.pincode or "").isdigit() else 0, "Stcd": company.state_code},
        "BuyerDtls": buyer,
        "ItemList": items,
        "ValDtls": {"AssVal": float(ass_sum), "CgstVal": float(cg_sum), "SgstVal": float(sg_sum), "IgstVal": float(ig_sum),
                    "RndOffAmt": float(rnd), "TotInvVal": float(total)},
    }
    return payload, problems
