import hashlib
import json
from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.audit import audit, raise_exception
from app.core.deps import Scope, get_scope, require_roles
from app.core.money import ZERO, money
from app.database import get_db
from app.modules.accounts_payable.models import VendorBill
from app.modules.foundation.services import account_by_role, ensure_period_open, scoped_account
from app.modules.gstr2b.models import Gstr2bImport, Gstr2bInvoice
from app.modules.ledger.models import JournalEntry, JournalLine
from app.modules.ledger.services import Line, build_journal
from app.modules.gstr2b.services import books_not_in_2b, match_import, parse_2b, period_end

router = APIRouter(prefix="/api/gstr2b", tags=["GSTR-2B matching"])
ROLES = ("ACCOUNTS", "FINANCE_REVIEWER", "CA")
MAX_BYTES = 20 * 1024 * 1024


class ResolveIn(BaseModel):
    resolution: str = Field(pattern="^(ACCEPTED|IGNORED|DISPUTED)$")
    note: Optional[str] = None


class LinkIn(BaseModel):
    vendor_bill_id: int


def ser_import(i: Gstr2bImport) -> dict:
    return {f: getattr(i, f) for f in ["id", "period", "portal_gstin", "status", "summary", "uploaded_by", "uploaded_at"]}


def ser_row(r: Gstr2bInvoice) -> dict:
    return {f: getattr(r, f) for f in ["id", "supplier_gstin", "supplier_name", "doc_type", "doc_no", "doc_date", "taxable", "igst", "cgst",
                                        "sgst", "cess", "itc_available", "reverse_charge", "match_status", "vendor_bill_id", "note",
                                        "resolution", "resolution_note", "resolved_by"]}


@router.post("/upload", status_code=201)
async def upload(file: UploadFile = File(...), scope: Scope = Depends(require_roles(*ROLES)), db: Session = Depends(get_db)):
    raw = await file.read()
    if len(raw) > MAX_BYTES:
        raise HTTPException(status_code=413, detail="File too large (max 20 MB)")
    try:
        parsed = parse_2b(json.loads(raw.decode("utf-8-sig")))
    except (ValueError, UnicodeDecodeError) as e:
        raise HTTPException(status_code=422, detail=f"Could not read the file: {e}")
    digest = hashlib.sha256(raw).hexdigest()
    if db.query(Gstr2bImport).filter(Gstr2bImport.company_id == scope.company_id, Gstr2bImport.file_hash == digest).first():
        raise HTTPException(status_code=409, detail="This exact file was already uploaded")
    from app.modules.foundation.services import get_company
    co = get_company(db, scope)
    if co.gstin and parsed["portal_gstin"] and co.gstin.upper() != parsed["portal_gstin"]:
        raise HTTPException(status_code=422, detail=f"This GSTR-2B belongs to {parsed['portal_gstin']}, not this company ({co.gstin})")
    for old in db.query(Gstr2bImport).filter(Gstr2bImport.company_id == scope.company_id, Gstr2bImport.period == parsed["period"],
                                             Gstr2bImport.status == "ACTIVE"):
        old.status = "SUPERSEDED"
    imp = Gstr2bImport(tenant_id=scope.tenant_id, company_id=scope.company_id, period=parsed["period"], portal_gstin=parsed["portal_gstin"],
                       file_hash=digest, uploaded_by=scope.actor)
    db.add(imp)
    db.flush()
    for r in parsed["rows"]:
        db.add(Gstr2bInvoice(import_id=imp.id, company_id=scope.company_id, **r))
    db.flush()
    match_import(db, imp)
    audit(db, scope, "GSTR2B_IMPORTED", "gstr2b_import", imp.id, {"period": imp.period, "rows": len(parsed["rows"])})
    c = imp.summary["counts"]
    if c.get("MISSING_IN_BOOKS") or c.get("AMOUNT_MISMATCH"):
        raise_exception(db, scope.tenant_id, scope.company_id, f"GSTR2B_REVIEW_{imp.period}",
                        f"GSTR-2B {imp.period}: {c.get('MISSING_IN_BOOKS', 0)} invoice(s) missing in books, {c.get('AMOUNT_MISMATCH', 0)} amount mismatch(es). Review before claiming ITC.",
                        severity="MEDIUM", owner_role="ACCOUNTS", entity_type="gstr2b_import", entity_id=imp.id)
    db.commit()
    return ser_import(imp)


@router.get("/imports")
def imports(scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    return [ser_import(i) for i in db.query(Gstr2bImport).filter(Gstr2bImport.company_id == scope.company_id).order_by(Gstr2bImport.period.desc(), Gstr2bImport.id.desc())]


def _imp(db, scope, iid) -> Gstr2bImport:
    imp = db.query(Gstr2bImport).filter(Gstr2bImport.id == iid, Gstr2bImport.company_id == scope.company_id).first()
    if not imp:
        raise HTTPException(status_code=404, detail="Import not found")
    return imp


@router.get("/imports/{iid}")
def detail(iid: int, status: Optional[str] = None, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    imp = _imp(db, scope, iid)
    q = db.query(Gstr2bInvoice).filter(Gstr2bInvoice.import_id == iid)
    if status:
        q = q.filter(Gstr2bInvoice.match_status == status)
    return {**ser_import(imp), "rows": [ser_row(r) for r in q.order_by(Gstr2bInvoice.supplier_gstin, Gstr2bInvoice.doc_no)]}


@router.post("/imports/{iid}/rematch")
def rematch(iid: int, scope: Scope = Depends(require_roles(*ROLES)), db: Session = Depends(get_db)):
    imp = _imp(db, scope, iid)
    match_import(db, imp)
    audit(db, scope, "GSTR2B_REMATCHED", "gstr2b_import", imp.id)
    db.commit()
    return ser_import(imp)


@router.get("/imports/{iid}/books-not-in-2b")
def not_in_2b(iid: int, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    imp = _imp(db, scope, iid)
    rows = books_not_in_2b(db, scope.company_id, period_end(imp.period))
    return {"period": imp.period, "rows": rows, "itc_at_risk": sum((r["tax"] or ZERO for r in rows), ZERO)}


@router.post("/rows/{rid}/resolve")
def resolve(rid: int, data: ResolveIn, scope: Scope = Depends(require_roles(*ROLES)), db: Session = Depends(get_db)):
    r = db.query(Gstr2bInvoice).filter(Gstr2bInvoice.id == rid, Gstr2bInvoice.company_id == scope.company_id).first()
    if not r:
        raise HTTPException(status_code=404, detail="Row not found")
    r.resolution, r.resolution_note, r.resolved_by = data.resolution, data.note, scope.actor
    audit(db, scope, "GSTR2B_ROW_RESOLVED", "gstr2b_invoice", r.id, {"resolution": data.resolution})
    db.commit()
    return ser_row(r)


@router.post("/rows/{rid}/link")
def link(rid: int, data: LinkIn, scope: Scope = Depends(require_roles(*ROLES)), db: Session = Depends(get_db)):
    """Manually ties a GSTR-2B line to a vendor bill when the numbers differ in a way the rules cannot see."""
    r = db.query(Gstr2bInvoice).filter(Gstr2bInvoice.id == rid, Gstr2bInvoice.company_id == scope.company_id).first()
    b = db.query(VendorBill).filter(VendorBill.id == data.vendor_bill_id, VendorBill.company_id == scope.company_id).first()
    if not r or not b:
        raise HTTPException(status_code=404, detail="Row or bill not found")
    r.vendor_bill_id, r.match_status, r.note = b.id, "MATCHED", "MANUAL"
    audit(db, scope, "GSTR2B_ROW_LINKED", "gstr2b_invoice", r.id, {"vendor_bill_id": b.id})
    db.commit()
    return ser_row(r)


# ---- ITC reconciliation and GST payment -------------------------------------------------------------------------
HEADS = ("cgst", "sgst", "igst")


def _bal(db, scope, account_id: int, *, start: date | None, end: date, debit_positive: bool) -> Decimal:
    q = db.query(func.coalesce(func.sum(JournalLine.debit - JournalLine.credit), 0)).join(JournalEntry).filter(
        JournalEntry.company_id == scope.company_id, JournalEntry.status == "APPROVED", JournalLine.account_id == account_id,
        JournalEntry.entry_date <= end)
    if start:
        q = q.filter(JournalEntry.entry_date >= start)
    v = money(q.scalar())
    return v if debit_positive else -v


def _period_bounds(period: str) -> tuple[date, date]:
    try:
        y, m = int(period[:4]), int(period[5:7])
        start = date(y, m, 1)
    except (ValueError, IndexError):
        raise HTTPException(status_code=422, detail="Use period like 2026-11")
    return start, period_end(period)


def _gst_accounts(db, scope):
    return ({h: account_by_role(db, scope, f"INPUT_{h.upper()}") for h in HEADS},
            {h: account_by_role(db, scope, f"OUTPUT_{h.upper()}") for h in HEADS})


@router.get("/itc-reconciliation")
def itc_reconciliation(period: str, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    """Input GST in the books (posted vendor bills) against what the portal shows (GSTR-2B) and what is matched, per tax head.
    Nothing here claims ITC: the CA decides. 'books_not_matched' is the ITC at risk."""
    start, end = _period_bounds(period)
    inputs, _ = _gst_accounts(db, scope)
    imp = db.query(Gstr2bImport).filter(Gstr2bImport.company_id == scope.company_id, Gstr2bImport.period == period,
                                        Gstr2bImport.status == "ACTIVE").first()
    rows = db.query(Gstr2bInvoice).filter(Gstr2bInvoice.import_id == imp.id).all() if imp else []
    out = {}
    for h in HEADS:
        books = _bal(db, scope, inputs[h].id, start=start, end=end, debit_positive=True)
        sign = lambda r: -1 if r.doc_type == "CREDIT_NOTE" else 1
        portal = sum((sign(r) * money(getattr(r, h)) for r in rows if r.itc_available == "Y"), ZERO) if imp else None
        matched = sum((sign(r) * money(getattr(r, h)) for r in rows if r.itc_available == "Y" and r.match_status == "MATCHED"), ZERO) if imp else None
        out[h] = {"books_itc": books, "gstr2b_itc": portal, "matched_itc": matched,
                  "books_not_matched": (books - matched) if imp else None,
                  "portal_not_in_books": (portal - books) if imp else None,
                  "ledger_balance_to_date": _bal(db, scope, inputs[h].id, start=None, end=end, debit_positive=True)}
    tot = lambda k: (sum((out[h][k] for h in HEADS), ZERO) if imp or k in ("books_itc", "ledger_balance_to_date") else None)
    return {"period": period, "gstr2b_uploaded": bool(imp), "heads": out,
            "total": {k: tot(k) for k in ("books_itc", "gstr2b_itc", "matched_itc", "books_not_matched", "portal_not_in_books", "ledger_balance_to_date")}}


@router.get("/gst-settlement/suggestion")
def gst_settlement_suggestion(period: str, scope: Scope = Depends(require_roles(*ROLES)), db: Session = Depends(get_db)):
    """What is still due on the output GST accounts and what ITC is available, with a same-head set-off as a starting point.
    The CA may use IGST credit against CGST/SGST as the law allows; the amounts are edited before posting."""
    _, end = _period_bounds(period)
    inputs, outputs = _gst_accounts(db, scope)
    due = {h: _bal(db, scope, outputs[h].id, start=None, end=end, debit_positive=False) for h in HEADS}
    credit = {h: _bal(db, scope, inputs[h].id, start=None, end=end, debit_positive=True) for h in HEADS}
    use = {h: max(ZERO, min(due[h], credit[h])) for h in HEADS}
    cash = sum((max(ZERO, due[h]) - use[h] for h in HEADS), ZERO)
    return {"period": period, "output_due": due, "itc_available": credit, "suggested_itc_use": use, "suggested_cash": cash,
            "note": "Same-head set-off only. Cross-head utilisation (IGST against CGST/SGST) is the CA's call."}


class GstSettleIn(BaseModel):
    period: str
    payment_date: date
    reference: str = Field(min_length=3, max_length=60)          # challan CPIN, or NIL
    out_cgst: Decimal = Field(default=Decimal("0"), ge=0)
    out_sgst: Decimal = Field(default=Decimal("0"), ge=0)
    out_igst: Decimal = Field(default=Decimal("0"), ge=0)
    itc_cgst: Decimal = Field(default=Decimal("0"), ge=0)
    itc_sgst: Decimal = Field(default=Decimal("0"), ge=0)
    itc_igst: Decimal = Field(default=Decimal("0"), ge=0)
    cash_paid: Decimal = Field(default=Decimal("0"), ge=0)
    bank_account_id: Optional[int] = None
    notes: Optional[str] = None


@router.post("/gst-settlement", status_code=201)
def gst_settlement(data: GstSettleIn, scope: Scope = Depends(require_roles(*ROLES)), db: Session = Depends(get_db)):
    """Books the monthly GST payment: Dr output GST, Cr input GST (ITC used), Cr bank (cash paid). Waits for a different approver.
    Each head is capped at what the ledger holds, so ITC cannot go negative."""
    _, end = _period_bounds(data.period)
    inputs, outputs = _gst_accounts(db, scope)
    out_amt = {h: money(getattr(data, f"out_{h}")) for h in HEADS}
    itc_amt = {h: money(getattr(data, f"itc_{h}")) for h in HEADS}
    cash = money(data.cash_paid)
    if sum(out_amt.values(), ZERO) != sum(itc_amt.values(), ZERO) + cash:
        raise HTTPException(status_code=422, detail="Output GST cleared must equal ITC used plus cash paid")
    if not sum(out_amt.values(), ZERO):
        raise HTTPException(status_code=422, detail="Nothing to book")
    for h in HEADS:
        due = _bal(db, scope, outputs[h].id, start=None, end=end, debit_positive=False)
        have = _bal(db, scope, inputs[h].id, start=None, end=end, debit_positive=True)
        if out_amt[h] > due:
            raise HTTPException(status_code=422, detail=f"Output {h.upper()} cleared ({out_amt[h]}) is more than the ledger holds ({due})")
        if itc_amt[h] > have:
            raise HTTPException(status_code=422, detail=f"ITC {h.upper()} used ({itc_amt[h]}) is more than the ledger holds ({have})")
    lines = [Line(account_id=outputs[h].id, debit=out_amt[h], memo=f"GST {data.period}") for h in HEADS if out_amt[h]]
    lines += [Line(account_id=inputs[h].id, credit=itc_amt[h], memo=f"ITC used {data.period}") for h in HEADS if itc_amt[h]]
    if cash:
        if not data.bank_account_id:
            raise HTTPException(status_code=422, detail="Choose the bank account the cash was paid from")
        bank = scoped_account(db, scope, data.bank_account_id)
        if not bank.is_bank:
            raise HTTPException(status_code=422, detail="Not a bank account")
        lines.append(Line(account_id=bank.id, credit=cash, memo=data.reference))
    ensure_period_open(db, scope, data.payment_date)
    entry = build_journal(db, scope, entry_date=data.payment_date, lines=lines, voucher_type="Journal" if not cash else "Payment",
                          source_type="GST_PAYMENT", source_reference=data.reference,
                          idempotency_key=f"GST_PAYMENT:{data.period}:{data.reference}",
                          narration=f"GST payment for {data.period} ({data.reference}) {data.notes or ''}".strip())
    audit(db, scope, "GST_PAYMENT_POSTED", "journal", entry.id, {"period": data.period, "cash": cash})
    db.commit()
    return {"journal_id": entry.id, "status": entry.status, "total": entry.total_amount}
