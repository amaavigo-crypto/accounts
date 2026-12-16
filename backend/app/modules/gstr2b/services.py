"""GSTR-2B parsing and matching. Pure rules, no AI. Matching never claims ITC: it only reports."""
import re
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from sqlalchemy.orm import Session

from app.core.money import ZERO, money
from app.modules.accounts_payable.models import VendorBill
from app.modules.gstr2b.models import Gstr2bImport, Gstr2bInvoice
from app.modules.vendor_management.models import Vendor

TOL = Decimal("1.00")


def norm_doc(s: str) -> str:
    """Invoice numbers are typed differently in books and on the portal: INV/0042 == inv-42 == INV0042."""
    s = re.sub(r"[^A-Z0-9]", "", (s or "").upper())
    return re.sub(r"^0+(?=[0-9A-Z])", "", s) if s.isdigit() else re.sub(r"(?<=[A-Z])0+(?=\d)", "", s)


def _num(v) -> Decimal:
    try:
        return money(Decimal(str(v))) if v not in (None, "") else ZERO
    except InvalidOperation:
        return ZERO


def _date(v) -> date | None:
    for fmt in ("%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(str(v), fmt).date()
        except (ValueError, TypeError):
            continue
    return None


def parse_2b(payload: dict) -> dict:
    """Reads the GSTR-2B JSON as downloaded from the GST portal (data.docdata.b2b / cdnr)."""
    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    rtnprd = str(data.get("rtnprd") or payload.get("rtnprd") or "")
    if not re.fullmatch(r"\d{6}", rtnprd):
        raise ValueError("This does not look like a GSTR-2B file: return period (rtnprd) is missing")
    period = f"{rtnprd[2:]}-{rtnprd[:2]}"
    docs = data.get("docdata") or data
    rows = []
    for sup in docs.get("b2b") or []:
        for inv in sup.get("inv") or []:
            rows.append(dict(supplier_gstin=(sup.get("ctin") or "").upper(), supplier_name=sup.get("trdnm"), doc_type="INV",
                             doc_no=str(inv.get("inum") or ""), doc_date=_date(inv.get("dt")), taxable=_num(inv.get("txval")),
                             igst=_num(inv.get("igst")), cgst=_num(inv.get("cgst")), sgst=_num(inv.get("sgst")), cess=_num(inv.get("cess")),
                             itc_available=(inv.get("itcavl") or "Y")[:1].upper(), reverse_charge=(inv.get("rev") or "N")[:1].upper()))
    for sup in docs.get("cdnr") or []:
        for nt in sup.get("nt") or []:
            rows.append(dict(supplier_gstin=(sup.get("ctin") or "").upper(), supplier_name=sup.get("trdnm"),
                             doc_type="CREDIT_NOTE" if str(nt.get("typ") or "C").upper().startswith("C") else "DEBIT_NOTE",
                             doc_no=str(nt.get("ntnum") or ""), doc_date=_date(nt.get("ntdt")), taxable=_num(nt.get("txval")),
                             igst=_num(nt.get("igst")), cgst=_num(nt.get("cgst")), sgst=_num(nt.get("sgst")), cess=_num(nt.get("cess")),
                             itc_available=(nt.get("itcavl") or "Y")[:1].upper(), reverse_charge="N"))
    rows = [r for r in rows if r["supplier_gstin"] and r["doc_no"]]
    return {"period": period, "portal_gstin": (data.get("gstin") or "").upper(), "rows": rows}


def _bill_tax(b: VendorBill) -> Decimal:
    return money(b.tax_amount or 0)


def match_import(db: Session, imp: Gstr2bImport) -> dict:
    """Matches every row of an import to vendor bills. Re-runnable. Manual links (vendor_bill_id set + note MANUAL) are kept."""
    rows = db.query(Gstr2bInvoice).filter(Gstr2bInvoice.import_id == imp.id).all()
    vendors = {v.id: v for v in db.query(Vendor).filter(Vendor.company_id == imp.company_id).all()}
    by_gstin: dict[str, list[VendorBill]] = {}
    for b in db.query(VendorBill).filter(VendorBill.company_id == imp.company_id, VendorBill.status != "CANCELLED").all():
        v = vendors.get(b.vendor_id)
        if v and v.gstin:
            by_gstin.setdefault(v.gstin.strip().upper(), []).append(b)
    used = {r.vendor_bill_id for r in rows if r.note == "MANUAL" and r.vendor_bill_id}
    for r in rows:
        if r.note == "MANUAL":
            continue
        r.vendor_bill_id, r.note = None, None
        if r.doc_type != "INV":
            r.match_status = "REVIEW"
            r.note = "Supplier credit/debit note: check the books for a matching adjustment"
            continue
        cands = [b for b in by_gstin.get(r.supplier_gstin, []) if b.id not in used]
        tax2b = r.igst + r.cgst + r.sgst
        exact = [b for b in cands if norm_doc(b.bill_number) == norm_doc(r.doc_no)]
        if exact:
            b = exact[0]
            used.add(b.id)
            r.vendor_bill_id = b.id
            if abs(money(b.subtotal) - r.taxable) <= TOL and abs(_bill_tax(b) - tax2b) <= TOL:
                r.match_status = "MATCHED"
            else:
                r.match_status = "AMOUNT_MISMATCH"
                r.note = f"Books: taxable {money(b.subtotal)}, tax {_bill_tax(b)}. GSTR-2B: taxable {r.taxable}, tax {tax2b}."
            continue
        near = [b for b in cands if abs(money(b.subtotal) - r.taxable) <= TOL and abs(_bill_tax(b) - tax2b) <= TOL
                and (not r.doc_date or abs((b.bill_date - r.doc_date).days) <= 90)]
        if near:
            b = near[0]
            used.add(b.id)
            r.vendor_bill_id, r.match_status = b.id, "PROBABLE"
            r.note = f"Same supplier and amounts, but bill number differs (books: {b.bill_number})"
        else:
            r.match_status = "MISSING_IN_BOOKS"
            r.note = "Supplier reported this invoice but no vendor bill matches it"
    counts: dict[str, int] = {}
    itc_total = itc_matched = ZERO
    for r in rows:
        counts[r.match_status] = counts.get(r.match_status, 0) + 1
        if r.doc_type == "INV" and r.itc_available == "Y":
            itc_total += r.igst + r.cgst + r.sgst
            if r.match_status == "MATCHED":
                itc_matched += r.igst + r.cgst + r.sgst
    imp.summary = {"counts": counts, "invoices": len(rows), "itc_in_2b": str(itc_total), "itc_matched": str(itc_matched)}
    return imp.summary


def period_end(period: str) -> date:
    y, m = int(period[:4]), int(period[5:7])
    return date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)


def books_not_in_2b(db: Session, company_id: int, up_to: date) -> list[dict]:
    """Vendor bills with input GST that no active GSTR-2B contains yet: the ITC at risk."""
    matched = {vid for (vid,) in db.query(Gstr2bInvoice.vendor_bill_id).join(Gstr2bImport, Gstr2bImport.id == Gstr2bInvoice.import_id).filter(
        Gstr2bImport.company_id == company_id, Gstr2bImport.status == "ACTIVE", Gstr2bInvoice.vendor_bill_id.isnot(None))}
    vendors = {v.id: v for v in db.query(Vendor).filter(Vendor.company_id == company_id).all()}
    out = []
    for b in db.query(VendorBill).filter(VendorBill.company_id == company_id, VendorBill.status != "CANCELLED", VendorBill.bill_date <= up_to,
                                         VendorBill.tax_amount > 0).order_by(VendorBill.bill_date):
        v = vendors.get(b.vendor_id)
        if b.id in matched or not v:
            continue
        out.append({"vendor_bill_id": b.id, "vendor_name": v.name, "vendor_gstin": v.gstin, "bill_number": b.bill_number,
                    "bill_date": b.bill_date, "taxable": b.subtotal, "tax": b.tax_amount,
                    "reason": "Vendor has no GSTIN on file" if not v.gstin else "Not in any uploaded GSTR-2B: supplier may not have filed yet"})
    return out
