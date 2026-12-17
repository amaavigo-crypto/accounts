import csv
import io
import re
from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.deps import Scope, get_scope, require_roles
from app.core.money import ZERO, money
from app.database import get_db
from app.modules.accounts_payable.models import VendorBill
from app.modules.foundation.services import account_by_role, scoped_account
from app.modules.ledger.models import JournalEntry
from app.modules.ledger.services import Line, build_journal
from app.modules.payables_posting.models import BillPostingRequest
from app.modules.tds.models import TdsChallan, TdsReturn
from app.modules.vendor_management.models import Vendor

router = APIRouter(prefix="/api/tds", tags=["TDS returns"])
ROLES = ("ACCOUNTS", "FINANCE_REVIEWER", "CA")
QUARTERS = {"Q1": (4, 6), "Q2": (7, 9), "Q3": (10, 12), "Q4": (1, 3)}


def quarter_range(fy: str, q: str) -> tuple[date, date]:
    if not re.fullmatch(r"\d{4}-\d{2}", fy) or q not in QUARTERS:
        raise HTTPException(status_code=422, detail="Use fy like 2026-27 and quarter Q1..Q4")
    start_year = int(fy[:4])
    if int(fy[5:]) != (start_year + 1) % 100:
        raise HTTPException(status_code=422, detail="Financial year must be consecutive, e.g. 2026-27")
    m1, m2 = QUARTERS[q]
    y = start_year + (1 if m1 < 4 else 0)
    end_day = {3: 31, 6: 30, 9: 30, 12: 31}[m2]
    return date(y, m1, 1), date(y, m2, end_day)


def deposit_due(d: date) -> date:
    """TDS deducted in a month is due by the 7th of the next month (30 April for March)."""
    if d.month == 3:
        return date(d.year, 4, 30)
    return date(d.year + (d.month == 12), d.month % 12 + 1, 7)


def filing_due(fy: str, q: str) -> date:
    """Form 26Q due dates: Q1 31 Jul, Q2 31 Oct, Q3 31 Jan, Q4 31 May."""
    y = int(fy[:4])
    return {"Q1": date(y, 7, 31), "Q2": date(y, 10, 31), "Q3": date(y + 1, 1, 31), "Q4": date(y + 1, 5, 31)}[q]


def deductions(db: Session, scope: Scope, fy: str, q: str) -> list[dict]:
    start, end = quarter_range(fy, q)
    rows = db.query(BillPostingRequest, VendorBill, Vendor).join(VendorBill, VendorBill.id == BillPostingRequest.vendor_bill_id) \
        .join(Vendor, Vendor.id == VendorBill.vendor_id).filter(
            BillPostingRequest.company_id == scope.company_id, BillPostingRequest.kind == "BILL", BillPostingRequest.status == "POSTED",
            BillPostingRequest.tds_amount > 0, VendorBill.bill_date >= start, VendorBill.bill_date <= end).order_by(VendorBill.bill_date).all()
    out = []
    for req, bill, v in rows:
        base = money(bill.subtotal)
        pan = (v.pan or "").strip().upper()
        issues = []
        if not re.fullmatch(r"[A-Z]{5}[0-9]{4}[A-Z]", pan):
            issues.append("PAN missing/invalid: TDS must be at the higher rate (20%) under s.206AA; a wrong PAN also fails the return")
        out.append({"vendor_id": v.id, "deductee_name": v.name, "pan": pan or None, "section": req.tds_section, "bill_number": bill.bill_number,
                    "deduction_date": bill.bill_date, "amount_credited": base, "tds": money(req.tds_amount),
                    "rate_pct": (money(req.tds_amount) * 100 / base).quantize(Decimal("0.01")) if base else None,
                    "deposit_due": deposit_due(bill.bill_date), "issues": issues})
    return out


class ChallanIn(BaseModel):
    fy_code: str
    quarter: str
    section: str = Field(min_length=2, max_length=40)
    bsr_code: str = Field(pattern=r"^\d{7}$")
    challan_serial: str = Field(pattern=r"^\d{5}$")
    deposit_date: date
    tax_amount: Decimal = Field(gt=0)
    interest: Decimal = Field(default=Decimal("0"), ge=0)
    late_fee: Decimal = Field(default=Decimal("0"), ge=0)
    notes: Optional[str] = None
    bank_account_id: Optional[int] = None    # if given, the challan is posted to the books straight away (pending approval)


class PostChallanIn(BaseModel):
    bank_account_id: int


class ReturnIn(BaseModel):
    fy_code: str
    quarter: str
    status: str = Field(default="PREPARED", pattern="^(PREPARED|FILED)$")
    token_number: Optional[str] = None
    filed_on: Optional[date] = None
    notes: Optional[str] = None


def ser_challan(c: TdsChallan) -> dict:
    return {f: getattr(c, f) for f in ["id", "fy_code", "quarter", "section", "bsr_code", "challan_serial", "deposit_date", "tax_amount",
                                        "interest", "late_fee", "notes", "journal_id", "created_by"]}


def post_challan(db: Session, scope: Scope, c: TdsChallan, bank_account_id: int) -> JournalEntry:
    """Dr TDS payable (tax) and interest/penalty expense, Cr bank. Pending approval like every other journal."""
    if c.journal_id:
        raise HTTPException(status_code=409, detail="This challan is already posted to the books")
    bank = scoped_account(db, scope, bank_account_id)
    if not bank.is_bank:
        raise HTTPException(status_code=422, detail="Not a bank account")
    tax, extra = money(c.tax_amount), money(c.interest) + money(c.late_fee)
    lines = [Line(account_id=account_by_role(db, scope, "TDS_PAYABLE").id, debit=tax, memo=f"TDS {c.section} {c.fy_code} {c.quarter}")]
    if extra:
        lines.append(Line(account_id=account_by_role(db, scope, "STATUTORY_PENALTY").id, debit=extra, memo="Interest / late fee on TDS"))
    lines.append(Line(account_id=bank.id, credit=tax + extra, memo=f"BSR {c.bsr_code} serial {c.challan_serial}"))
    entry = build_journal(db, scope, entry_date=c.deposit_date, lines=lines, voucher_type="Payment", source_type="TDS_CHALLAN",
                          source_id=c.id, source_reference=f"{c.bsr_code}/{c.challan_serial}", idempotency_key=f"TDS_CHALLAN:{c.id}",
                          narration=f"TDS deposit {c.section} {c.fy_code} {c.quarter}")
    c.journal_id = entry.id
    audit(db, scope, "TDS_CHALLAN_POSTED", "tds_challan", c.id, {"journal_id": entry.id})
    return entry


@router.get("/deductions")
def list_deductions(fy: str, quarter: str, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    return deductions(db, scope, fy, quarter)


@router.get("/summary")
def summary(fy: str, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    """Per quarter and section: deducted vs deposited, and what is still unpaid."""
    out = []
    for q in QUARTERS:
        ded = deductions(db, scope, fy, q)
        chal = db.query(TdsChallan).filter(TdsChallan.company_id == scope.company_id, TdsChallan.fy_code == fy, TdsChallan.quarter == q).all()
        sections = sorted({d["section"] for d in ded} | {c.section for c in chal})
        ret = db.query(TdsReturn).filter(TdsReturn.company_id == scope.company_id, TdsReturn.fy_code == fy, TdsReturn.quarter == q, TdsReturn.form == "26Q").first()
        rows = []
        for s in sections:
            dt = sum((d["tds"] for d in ded if d["section"] == s), ZERO)
            dp = sum((money(c.tax_amount) for c in chal if c.section == s), ZERO)
            rows.append({"section": s, "deducted": dt, "deposited": dp, "unpaid": dt - dp})
        out.append({"quarter": q, "range": [str(x) for x in quarter_range(fy, q)], "deducted": sum((r["deducted"] for r in rows), ZERO),
                    "deposited": sum((r["deposited"] for r in rows), ZERO), "unpaid": sum((r["unpaid"] for r in rows), ZERO),
                    "pan_issues": sum(1 for d in ded if d["issues"]), "sections": rows,
                    "return_status": ret.status if ret else "NOT_PREPARED", "token_number": ret.token_number if ret else None,
                    "filing_due": str(filing_due(fy, q))})
    return {"fy": fy, "quarters": out}


@router.post("/challans", status_code=201)
def add_challan(data: ChallanIn, scope: Scope = Depends(require_roles(*ROLES)), db: Session = Depends(get_db)):
    quarter_range(data.fy_code, data.quarter)
    bank_account_id = data.bank_account_id
    if bank_account_id:
        b = scoped_account(db, scope, bank_account_id)
        if not b.is_bank:
            raise HTTPException(status_code=422, detail="Not a bank account")
    if db.query(TdsChallan).filter(TdsChallan.company_id == scope.company_id, TdsChallan.bsr_code == data.bsr_code,
                                   TdsChallan.deposit_date == data.deposit_date, TdsChallan.challan_serial == data.challan_serial).first():
        raise HTTPException(status_code=409, detail="This challan is already recorded")
    c = TdsChallan(tenant_id=scope.tenant_id, company_id=scope.company_id, created_by=scope.actor, **data.model_dump(exclude={"bank_account_id"}))
    db.add(c)
    db.flush()
    audit(db, scope, "TDS_CHALLAN_RECORDED", "tds_challan", c.id, {"amount": c.tax_amount, "section": c.section})
    if bank_account_id:
        post_challan(db, scope, c, bank_account_id)
    db.commit()
    return ser_challan(c)


@router.post("/challans/{challan_id}/post", status_code=201)
def post_existing_challan(challan_id: int, data: PostChallanIn, scope: Scope = Depends(require_roles(*ROLES)), db: Session = Depends(get_db)):
    """For challans recorded before they were linked to the ledger: posts them now, so TDS payable is cleared."""
    c = db.query(TdsChallan).filter(TdsChallan.id == challan_id, TdsChallan.company_id == scope.company_id).with_for_update().first()
    if not c:
        raise HTTPException(status_code=404, detail="Challan not found")
    post_challan(db, scope, c, data.bank_account_id)
    db.commit()
    return ser_challan(c)


@router.get("/challans")
def list_challans(fy: Optional[str] = None, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    q = db.query(TdsChallan).filter(TdsChallan.company_id == scope.company_id)
    if fy:
        q = q.filter(TdsChallan.fy_code == fy)
    return [ser_challan(c) for c in q.order_by(TdsChallan.deposit_date.desc())]


@router.get("/export")
def export_26q(fy: str, quarter: str, scope: Scope = Depends(require_roles(*ROLES)), db: Session = Depends(get_db)):
    """Deductee-wise data for Form 26Q as CSV. Load it into the return preparation utility / hand it to the CA.
    It is the data, not the FVU file."""
    rows = deductions(db, scope, fy, quarter)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Deductee PAN", "Deductee name", "Section", "Date of payment/credit", "Amount paid/credited", "TDS deducted", "Rate %", "Bill number", "Issues"])
    for r in rows:
        w.writerow([r["pan"] or "PANNOTAVBL", r["deductee_name"], r["section"], r["deduction_date"].strftime("%d/%m/%Y"), r["amount_credited"], r["tds"],
                    r["rate_pct"], r["bill_number"], "; ".join(r["issues"])])
    return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="26Q_{fy}_{quarter}.csv"'})


@router.post("/returns")
def save_return(data: ReturnIn, scope: Scope = Depends(require_roles(*ROLES)), db: Session = Depends(get_db)):
    quarter_range(data.fy_code, data.quarter)
    if data.status == "FILED" and not (data.token_number and data.filed_on):
        raise HTTPException(status_code=422, detail="A FILED return needs the token (acknowledgement) number and filing date")
    ded = sum((d["tds"] for d in deductions(db, scope, data.fy_code, data.quarter)), ZERO)
    dep = sum((money(c.tax_amount) for c in db.query(TdsChallan).filter(TdsChallan.company_id == scope.company_id, TdsChallan.fy_code == data.fy_code,
                                                                       TdsChallan.quarter == data.quarter)), ZERO)
    if data.status == "FILED" and dep < ded:
        raise HTTPException(status_code=422, detail=f"Cannot mark FILED: deducted {ded} but only {dep} deposited. Record the missing challans first.")
    r = db.query(TdsReturn).filter(TdsReturn.company_id == scope.company_id, TdsReturn.fy_code == data.fy_code, TdsReturn.quarter == data.quarter,
                                   TdsReturn.form == "26Q").first()
    if r and r.status == "FILED":
        raise HTTPException(status_code=409, detail="Return already marked FILED")
    if not r:
        r = TdsReturn(tenant_id=scope.tenant_id, company_id=scope.company_id, fy_code=data.fy_code, quarter=data.quarter, form="26Q", created_by=scope.actor)
        db.add(r)
    r.status, r.token_number, r.filed_on, r.notes, r.deducted_total, r.deposited_total = data.status, data.token_number, data.filed_on, data.notes, ded, dep
    db.flush()
    audit(db, scope, "TDS_RETURN_" + data.status, "tds_return", r.id, {"fy": data.fy_code, "quarter": data.quarter})
    db.commit()
    return {"id": r.id, "fy_code": r.fy_code, "quarter": r.quarter, "status": r.status, "token_number": r.token_number,
            "filed_on": r.filed_on, "deducted_total": r.deducted_total, "deposited_total": r.deposited_total}
