from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.deps import Scope, get_scope
from app.core.models import FinanceException
from app.core.money import ZERO, money
from app.database import get_db
from app.modules.accounts_receivable.models import ARInvoice
from app.modules.foundation.models import Account
from app.modules.integrations.tally.models import TallyOutbox
from app.modules.ledger import reports
from app.modules.ledger.models import JournalEntry, JournalLine
from app.modules.tax_invoices.models import CreditNote, TaxInvoice

router = APIRouter(prefix="/api/reports", tags=["MIS & Registers"])

BUCKETS = [("not_due", None, 0), ("1_30", 1, 30), ("31_60", 31, 60), ("61_90", 61, 90), ("90_plus", 91, None)]


def _bucket(days: int) -> str:
    if days <= 0:
        return "not_due"
    for name, lo, hi in BUCKETS[1:]:
        if days >= lo and (hi is None or days <= hi):
            return name
    return "90_plus"


@router.get("/receivables-ageing")
def receivables_ageing(as_of: Optional[date] = None, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    as_of = as_of or date.today()
    items = db.query(ARInvoice).filter(ARInvoice.company_id == scope.company_id, ARInvoice.outstanding_amount > 0,
                                       ARInvoice.status != "CANCELLED").all()
    totals: dict = {}
    by_client: dict = {}
    for ar in items:
        b = _bucket((as_of - ar.due_date).days)
        key = ar.currency
        totals.setdefault(key, {n: ZERO for n, _, _ in BUCKETS})[b] += Decimal(ar.outstanding_amount)
        c = by_client.setdefault((ar.client_id, ar.currency), {"client_id": ar.client_id, "client_name": ar.client_name,
                                                               "currency": ar.currency, **{n: ZERO for n, _, _ in BUCKETS}})
        c[b] += Decimal(ar.outstanding_amount)
    return {"as_of": as_of, "totals_by_currency": totals, "clients": list(by_client.values())}


@router.get("/gst-output-register")
def gst_output_register(date_from: date, date_to: date, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    """Basis for GSTR-1 preparation. CA review before filing."""
    invoices = db.query(TaxInvoice).filter(TaxInvoice.company_id == scope.company_id, TaxInvoice.status == "ISSUED",
                                           TaxInvoice.invoice_date >= date_from, TaxInvoice.invoice_date <= date_to).order_by(TaxInvoice.invoice_date).all()
    notes = db.query(CreditNote, TaxInvoice).join(TaxInvoice, TaxInvoice.id == CreditNote.tax_invoice_id).filter(
        CreditNote.company_id == scope.company_id, CreditNote.status == "ISSUED",
        CreditNote.note_date >= date_from, CreditNote.note_date <= date_to).all()
    rows = []
    for i in invoices:
        section = "EXP" if i.supply_type.startswith("EXPORT") else ("B2B" if i.client_gstin else "B2C")
        rows.append({"doc_type": "INVOICE", "section": section, "number": i.invoice_number, "date": i.invoice_date,
                     "client": i.client_name, "gstin": i.client_gstin, "place_of_supply": i.place_of_supply,
                     "supply_type": i.supply_type, "currency": i.currency, "exchange_rate": i.exchange_rate,
                     "taxable": i.taxable_total, "cgst": i.cgst_total, "sgst": i.sgst_total, "igst": i.igst_total, "irn": i.irn})
    for n, i in notes:
        rows.append({"doc_type": "CREDIT_NOTE", "section": "CDNR" if i.client_gstin else "CDNUR", "number": n.note_number,
                     "date": n.note_date, "original_invoice": i.invoice_number, "client": i.client_name, "gstin": i.client_gstin,
                     "place_of_supply": i.place_of_supply, "supply_type": i.supply_type, "currency": i.currency,
                     "exchange_rate": i.exchange_rate, "taxable": -n.taxable_value, "cgst": -n.cgst, "sgst": -n.sgst, "igst": -n.igst})
    summary = {k: sum((Decimal(r[k]) * Decimal(r["exchange_rate"]) for r in rows), ZERO).quantize(Decimal("0.01")) for k in ("taxable", "cgst", "sgst", "igst")}
    return {"from": date_from, "to": date_to, "rows": rows, "summary_inr": summary}


def _role_balance(db, company_id, role=None, bank=False, as_of=None):
    q = db.query(func.coalesce(func.sum(JournalLine.debit - JournalLine.credit), 0)).join(
        JournalEntry, JournalEntry.id == JournalLine.entry_id).join(Account, Account.id == JournalLine.account_id).filter(
        JournalEntry.company_id == company_id, JournalEntry.status == "APPROVED", JournalEntry.entry_date <= (as_of or date.today()))
    q = q.filter(Account.is_bank.is_(True)) if bank else q.filter(Account.system_role == role)
    return money(q.scalar())


@router.get("/dashboard")
def dashboard(scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    """Founder MIS. Book figures come from approved journals; sync health shows
    whether Tally agrees."""
    today = date.today()
    month_start = today.replace(day=1)
    pl = reports.profit_and_loss(db, scope.company_id, month_start, today)
    overdue = db.query(func.coalesce(func.sum(ARInvoice.outstanding_amount), 0)).filter(
        ARInvoice.company_id == scope.company_id, ARInvoice.outstanding_amount > 0, ARInvoice.due_date < today,
        ARInvoice.currency == "INR", ARInvoice.status != "CANCELLED").scalar()
    sync = dict(db.query(TallyOutbox.status, func.count()).filter(TallyOutbox.company_id == scope.company_id).group_by(TallyOutbox.status).all())
    open_exc = dict(db.query(FinanceException.severity, func.count()).filter(
        FinanceException.company_id == scope.company_id, FinanceException.status == "OPEN").group_by(FinanceException.severity).all())
    return {
        "as_of": today,
        "bank_balance": _role_balance(db, scope.company_id, bank=True),
        "receivables": _role_balance(db, scope.company_id, "RECEIVABLE"),
        "receivables_overdue_inr_open_items": money(overdue),
        "customer_advances": -_role_balance(db, scope.company_id, "CUSTOMER_ADVANCE"),
        "payables": -_role_balance(db, scope.company_id, "PAYABLE"),
        "tds_receivable": _role_balance(db, scope.company_id, "TDS_RECEIVABLE"),
        "output_gst_balance": -(_role_balance(db, scope.company_id, "OUTPUT_CGST") + _role_balance(db, scope.company_id, "OUTPUT_SGST")
                                + _role_balance(db, scope.company_id, "OUTPUT_IGST")),
        "month_income": pl["total_income"],
        "month_expenses": pl["total_expenses"],
        "month_surplus": pl["net_profit"],
        "tally_sync": sync,
        "open_exceptions": open_exc,
        "note": "Book figures from approved journals in this system. Treat as reconciled only when tally_sync has no FAILED/UNCERTAIN/REVIEW items.",
    }
