"""Home screen, search and record history. Read-only: every action still goes through its own module."""
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.deps import Scope, get_scope
from app.core.models import AuditEvent, FinanceException, User
from app.core.money import ZERO, money
from app.database import get_db
from app.modules.accounts_payable.models import VendorBill, VendorPayment
from app.modules.accounts_receivable.models import ARInvoice, ARReminderLog
from app.modules.banking.models import BankStatementLine
from app.modules.budgets.models import Budget
from app.modules.client_management.models import Client
from app.modules.compliance.models import ComplianceObligation, ComplianceTask
from app.modules.forex.models import ForexRemittance
from app.modules.foundation.models import Account, FinancialPeriod, ServiceItem, TaxRule
from app.modules.foundation.services import approval_problem, get_company, solo_allowed
from app.modules.invoice_processing.models import InvoiceDocument
from app.modules.ledger.models import JournalEntry
from app.modules.payables_posting.models import BillPostingRequest
from app.modules.proforma_invoices.models import ProformaInvoice
from app.modules.receipts.models import Receipt
from app.modules.reporting.routes import _role_balance
from app.modules.revenue_ops.models import Contract
from app.modules.tax_invoices.models import CreditNote, TaxInvoice
from app.modules.vendor_management.models import Vendor

router = APIRouter(prefix="/api/workspace", tags=["Workspace"])
PER_KIND = 5


class _Todos:
    """Collects to-dos; long lists of one kind are cut to PER_KIND plus one 'and N more' row."""

    def __init__(self):
        self.rows = []

    def add(self, kind, rank, path, items):
        items = list(items)
        for i in items[:PER_KIND]:
            self.rows.append({"kind": kind, "rank": rank, "amount": None, "currency": "INR", "due": None, "path": path, "action": "Open", **i})
        if len(items) > PER_KIND:
            self.rows.append({"kind": kind, "rank": rank, "key": f"{kind}-more", "title": f"{len(items) - PER_KIND} more like this", "why": "",
                              "amount": None, "currency": "INR", "due": None, "path": path, "action": "See all"})


def _names(db, emails) -> dict:
    emails = {e for e in emails if e}
    return dict(db.query(User.email, User.full_name).filter(User.email.in_(emails)).all()) if emails else {}


def _days(d: date, today: date) -> str:
    n = (d - today).days
    if n < 0:
        return f"{-n} day{'s' if n != -1 else ''} late"
    return "Due today" if n == 0 else "Due tomorrow" if n == 1 else f"Due in {n} days"


def _todos(db: Session, scope: Scope) -> list[dict]:
    cid, today, me = scope.company_id, date.today(), scope.actor
    t = _Todos()
    solo = solo_allowed(db, scope)
    vendors = dict(db.query(Vendor.id, Vendor.name).filter(Vendor.company_id == cid).all())
    by = {}

    def who(email):
        if email not in by:
            by.update(_names(db, [email]) or {email: email})
        return "You" if email == me else by.get(email, email)

    def may(txn, amount, maker):
        return approval_problem(db, scope, txn, amount, maker) is None

    def may_simple(maker, *roles):
        return scope.has(*roles) and (maker != me or solo)

    def pending(model):
        return db.query(model).filter(model.company_id == cid, model.status == "PENDING_APPROVAL").order_by(model.id)

    # ---- approvals
    t.add("approve_invoice", 1, "/sales/invoices", (
        {"key": f"inv-{i.id}", "title": f"Approve invoice for {i.client_name}", "why": f"{who(i.created_by)} prepared it", "amount": i.grand_total,
         "currency": i.currency, "path": f"/sales/invoices/{i.id}", "action": "Review"}
        for i in pending(TaxInvoice) if may("TAX_INVOICE", i.grand_total_base, i.created_by)))
    notes = db.query(CreditNote, TaxInvoice).join(TaxInvoice, TaxInvoice.id == CreditNote.tax_invoice_id).filter(
        CreditNote.company_id == cid, CreditNote.status == "PENDING_APPROVAL").order_by(CreditNote.id)
    t.add("approve_credit_note", 1, "/sales/invoices", (
        {"key": f"cn-{n.id}", "title": f"Approve credit note for {i.client_name}", "why": f"Against {i.invoice_number}. {who(n.created_by)} prepared it",
         "amount": n.total, "currency": i.currency, "path": f"/sales/invoices/{i.id}", "action": "Review"}
        for n, i in notes if may("CREDIT_NOTE", Decimal(n.total) * Decimal(i.exchange_rate), n.created_by)))
    clients = dict(db.query(Client.id, Client.legal_name).filter(Client.company_id == cid).all())
    t.add("approve_receipt", 1, "/sales/received", (
        {"key": f"rc-{r.id}", "title": f"Approve money received from {clients.get(r.client_id, 'client')}", "why": f"{who(r.created_by)} entered it. Ref {r.bank_reference}",
         "amount": r.gross_amount, "action": "Review"} for r in pending(Receipt) if may("RECEIPT", r.gross_amount, r.created_by)))
    t.add("approve_forex", 1, "/sales/foreign", (
        {"key": f"fx-{r.id}", "title": f"Approve foreign payment from {clients.get(r.client_id, 'client')}", "why": f"{who(r.created_by)} entered it. Ref {r.bank_reference}",
         "amount": r.foreign_amount, "currency": r.currency, "action": "Review"}
        for r in pending(ForexRemittance) if may("RECEIPT", r.inr_received + r.bank_charges, r.created_by)))
    bill_rows, pay_rows = [], []
    for r in pending(BillPostingRequest):
        bill = db.get(VendorBill, r.vendor_bill_id)
        vendor = vendors.get(bill.vendor_id, "vendor")
        row = {"why": f"{who(r.created_by)} prepared it. Bill {bill.bill_number}", "path": f"/purchases/bills/{bill.id}", "action": "Review"}
        if r.kind == "BILL" and may("VENDOR_BILL", bill.total_amount, r.created_by):
            bill_rows.append({**row, "key": f"bp-{r.id}", "title": f"Approve bill from {vendor}", "amount": bill.total_amount})
        elif r.kind == "PAYMENT":
            pay = db.get(VendorPayment, r.vendor_payment_id)
            if pay and may("VENDOR_PAYMENT", pay.amount, r.created_by):
                pay_rows.append({**row, "key": f"pp-{r.id}", "title": f"Approve payment to {vendor}", "amount": pay.amount})
    t.add("approve_bill", 1, "/purchases/bills", bill_rows)
    t.add("approve_payment", 1, "/purchases/bills", pay_rows)
    t.add("approve_proforma", 2, "/sales/proforma", (
        {"key": f"pf-{p.id}", "title": f"Approve proforma for {p.client_name}", "why": f"{who(p.submitted_by)} prepared it", "amount": p.total_amount,
         "currency": p.currency, "action": "Review"} for p in pending(ProformaInvoice) if may_simple(p.submitted_by, "APPROVER", "FINANCE_REVIEWER")))
    t.add("approve_journal", 2, "/reports/journals", (
        {"key": f"jv-{j.id}", "title": "Approve manual journal", "why": f"{who(j.created_by)}: {(j.narration or '')[:80]}", "amount": j.total_amount, "action": "Review"}
        for j in pending(JournalEntry) if may("JOURNAL", j.total_amount, j.created_by)))
    drafts = db.query(Contract).filter(Contract.company_id == cid, Contract.status == "DRAFT").order_by(Contract.id)
    t.add("approve_contract", 2, "/sales/contracts", (
        {"key": f"ct-{c.id}", "title": f"Activate contract for {clients.get(c.client_id, 'client')}", "why": f"{c.contract_no}, {c.title}", "action": "Review"}
        for c in drafts if may_simple(c.created_by, "APPROVER", "FINANCE_REVIEWER")))
    t.add("approve_budget", 3, "/reports/budgets", (
        {"key": f"bg-{b.id}", "title": f"Approve budget {b.name}", "why": f"{who(b.created_by)} prepared it", "action": "Review"}
        for b in db.query(Budget).filter(Budget.company_id == cid, Budget.status == "DRAFT") if may_simple(b.created_by, "APPROVER", "FINANCE_REVIEWER")))

    # ---- sales work
    if scope.has("ACCOUNTS", "SALES", "FINANCE_REVIEWER"):
        mine = db.query(TaxInvoice).filter(TaxInvoice.company_id == cid, TaxInvoice.status == "DRAFT").order_by(TaxInvoice.id.desc())
        t.add("draft_invoice", 4, "/sales/invoices", (
            {"key": f"dr-{i.id}", "title": f"Finish invoice for {i.client_name}", "why": f"Sent back: {i.rejected_reason}" if i.rejected_reason else "Saved as a draft",
             "amount": i.grand_total, "currency": i.currency, "path": f"/sales/invoices/{i.id}", "action": "Continue"} for i in mine))
        t.add("client_setup", 5, "/sales/clients", (
            {"key": f"cl-{c.id}", "title": f"Finish setting up {c.legal_name}", "why": "Needed before you can send them an invoice", "path": f"/sales/clients/{c.id}", "action": "Continue"}
            for c in db.query(Client).filter(Client.company_id == cid, Client.status.in_(["DRAFT", "PENDING_APPROVAL"])).order_by(Client.id.desc())))
    if scope.has("ACCOUNTS", "FINANCE_REVIEWER", "APPROVER"):
        ready = db.query(TaxInvoice).filter(TaxInvoice.company_id == cid, TaxInvoice.status == "APPROVED").order_by(TaxInvoice.id)
        t.add("issue_invoice", 2, "/sales/invoices", (
            {"key": f"is-{i.id}", "title": f"Issue invoice for {i.client_name}",
             "why": "Approved. It needs its e-invoice number first" if i.irn_required == "YES" and not i.irn else "Approved and ready",
             "amount": i.grand_total, "currency": i.currency, "path": f"/sales/invoices/{i.id}", "action": "Issue"} for i in ready))
    if scope.has("ACCOUNTS", "SALES", "FINANCE_REVIEWER", "APPROVER"):
        late = db.query(ARInvoice).filter(ARInvoice.company_id == cid, ARInvoice.outstanding_amount > 0, ARInvoice.due_date < today,
                                          ARInvoice.status != "CANCELLED").order_by(ARInvoice.due_date)
        t.add("late_client", 3, "/sales/owed", (
            {"key": f"ar-{a.id}", "title": f"{a.client_name} has not paid", "why": f"{a.invoice_number}, {_days(a.due_date, today)}", "amount": a.outstanding_amount,
             "currency": a.currency, "due": a.due_date, "action": "Follow up"} for a in late))
        n = db.query(ARReminderLog).filter(ARReminderLog.company_id == cid, ARReminderLog.status.in_(["DRAFT", "NEEDS_EMAIL", "APPROVED"])).count()
        if n:
            t.add("reminders", 3, "/sales/owed", [{"key": "reminders", "title": f"Check {n} payment reminder{'s' if n > 1 else ''}", "why": "Nothing is emailed until you send it", "action": "Check"}])

    # ---- purchases work
    if scope.has("ACCOUNTS", "FINANCE_REVIEWER", "APPROVER"):
        n = db.query(InvoiceDocument).filter(InvoiceDocument.company_id == cid, InvoiceDocument.review_status == "PENDING",
                                             InvoiceDocument.automation_status.in_(["READY", "FAILED"])).count()
        if n:
            t.add("inbox", 2, "/purchases/upload", [{"key": "inbox", "title": f"Check {n} uploaded bill{'s' if n > 1 else ''}", "why": "Details are filled in from the file", "action": "Check"}])
    if scope.has("ACCOUNTS", "FINANCE_REVIEWER"):
        active = db.query(VendorBill).filter(VendorBill.company_id == cid, VendorBill.status != "CANCELLED").order_by(VendorBill.due_date).all()
        waiting = {(r.vendor_bill_id, r.kind) for r in pending(BillPostingRequest)}
        unbooked, due = [], []
        for b in active:
            row = {"amount": b.total_amount, "currency": b.currency or "INR", "due": b.due_date, "path": f"/purchases/bills/{b.id}"}
            if not b.journal_id:
                if (b.id, "BILL") not in waiting:
                    unbooked.append({**row, "key": f"vb-{b.id}", "title": f"Send bill from {vendors.get(b.vendor_id)} for approval", "why": f"Bill {b.bill_number}", "action": "Check"})
                continue
            left = money(b.total_amount) - money(b.tds_amount) - sum((money(p.amount) for p in b.payments), ZERO)
            if left > 0 and b.due_date <= today + timedelta(days=7):
                due.append({**row, "key": f"vp-{b.id}", "title": f"Pay {vendors.get(b.vendor_id)}", "why": f"Bill {b.bill_number}, {_days(b.due_date, today)}", "amount": left, "action": "Pay"})
        t.add("book_bill", 4, "/purchases/bills", unbooked)
        t.add("pay_bill", 2, "/purchases/bills", due)
        n = db.query(BankStatementLine).filter(BankStatementLine.company_id == cid, BankStatementLine.status == "UNMATCHED").count()
        if n:
            t.add("bank_match", 5, "/bank", [{"key": "bank-u", "title": f"Match {n} bank line{'s' if n > 1 else ''}", "why": "Not linked to an entry in your books yet", "action": "Match"}])
    if scope.has("FINANCE_REVIEWER", "APPROVER"):
        n = db.query(BankStatementLine).filter(BankStatementLine.company_id == cid, BankStatementLine.status == "SUGGESTED").count()
        if n:
            t.add("bank_confirm", 4, "/bank", [{"key": "bank-s", "title": f"Confirm {n} bank match{'es' if n > 1 else ''}", "why": "A match is suggested for each", "action": "Confirm"}])

    # ---- tax dates, setup, problems
    if scope.has("ACCOUNTS", "FINANCE_REVIEWER", "CA", "APPROVER"):
        rows = db.query(ComplianceTask, ComplianceObligation).join(ComplianceObligation).filter(
            ComplianceTask.company_id == cid, ComplianceTask.status != "CLOSED", ComplianceTask.due_date <= today + timedelta(days=15)).order_by(ComplianceTask.due_date)
        t.add("tax_date", 2, "/tax/dates", (
            {"key": f"co-{k.id}", "title": f"{o.name}, {k.period_label}", "why": _days(k.due_date, today), "due": k.due_date, "action": "Open"} for k, o in rows))
    if "CA" in scope.roles:
        rules = db.query(TaxRule).filter(TaxRule.company_id == cid, TaxRule.status == "DRAFT", TaxRule.created_by != me).count()
        if rules:
            t.add("tax_rules", 1, "/settings/setup", [{"key": "tax-rules", "title": f"Approve {rules} tax rate{'s' if rules > 1 else ''}", "why": "Invoices cannot be made until rates are approved", "action": "Review"}])
    if scope.has("ADMIN"):
        co = get_company(db, scope)
        steps = sum(1 for ok in (co.gstin and co.state_code and co.legal_name, db.query(Account).filter(Account.company_id == cid).first(),
                                 db.query(FinancialPeriod).filter(FinancialPeriod.company_id == cid).first(),
                                 db.query(ServiceItem).filter(ServiceItem.company_id == cid).first()) if not ok)
        if steps:
            t.add("setup", 0, "/settings/setup", [{"key": "setup", "title": "Finish setting up your company", "why": f"{steps} step{'s' if steps > 1 else ''} left before you can send invoices", "action": "Continue"}])
    exc = [e for e in db.query(FinanceException).filter(FinanceException.company_id == cid, FinanceException.status == "OPEN").order_by(FinanceException.id.desc())
           if scope.has(e.owner_role, "FINANCE_REVIEWER", "APPROVER")]
    t.add("problem", 2, "/problems", ({"key": f"ex-{e.id}", "title": "Problem to fix", "why": e.message, "action": "Open"} for e in exc if e.severity in ("HIGH", "CRITICAL")))
    n = sum(1 for e in exc if e.severity not in ("HIGH", "CRITICAL"))
    if n:
        t.add("notes", 6, "/problems", [{"key": "notes", "title": f"{n} thing{'s' if n > 1 else ''} to check when you have time", "why": "Missing documents, tax credits to verify and similar", "action": "Open"}])
    return sorted(t.rows, key=lambda r: (r["rank"], r["due"] or date.max))


@router.get("/home")
def home(scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    auditor = scope.roles == {"AUDITOR"}
    out = {"todos": [] if auditor else _todos(db, scope), "money": None}
    if not scope.roles <= {"SALES"}:
        cid, today = scope.company_id, date.today()
        ar = db.query(ARInvoice).filter(ARInvoice.company_id == cid, ARInvoice.outstanding_amount > 0, ARInvoice.currency == "INR", ARInvoice.status != "CANCELLED").all()
        bills = [(b.due_date, money(b.total_amount) - money(b.tds_amount) - sum((money(p.amount) for p in b.payments), ZERO))
                 for b in db.query(VendorBill).filter(VendorBill.company_id == cid, VendorBill.status != "CANCELLED", or_(VendorBill.currency == "INR", VendorBill.currency.is_(None)))]
        foreign = db.query(ARInvoice).filter(ARInvoice.company_id == cid, ARInvoice.outstanding_amount > 0, ARInvoice.currency != "INR", ARInvoice.status != "CANCELLED").count()
        out["money"] = {"bank": _role_balance(db, cid, bank=True), "owed_to_you": sum((money(a.outstanding_amount) for a in ar), ZERO),
                        "owed_to_you_late": sum((money(a.outstanding_amount) for a in ar if a.due_date < today), ZERO), "foreign_open": foreign,
                        "you_owe": sum((x for _, x in bills), ZERO), "you_owe_week": sum((x for d, x in bills if d <= today + timedelta(days=7)), ZERO)}
    return out


@router.get("/search")
def search(q: str, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    """Clients, vendors, invoices, proformas, bills and receipts by name, number or exact amount."""
    q = q.strip()
    if len(q) < 2:
        return []
    cid = scope.company_id
    like = "%" + q.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_") + "%"
    try:
        amount = Decimal(q.replace(",", "").replace("₹", "").strip())
        amount = amount if amount.is_finite() and abs(amount) < Decimal("1e12") else None
    except InvalidOperation:
        amount = None

    def match(text_cols, money_col=None):
        tests = [c.ilike(like) for c in text_cols]
        if amount is not None and money_col is not None:
            tests.append(money_col == amount)
        return or_(*tests)

    out = []
    for c in db.query(Client).filter(Client.company_id == cid, match([Client.legal_name, Client.trade_name, Client.client_code])).limit(5):
        out.append({"type": "Client", "title": c.legal_name, "sub": c.client_code, "path": f"/sales/clients/{c.id}"})
    for i in db.query(TaxInvoice).filter(TaxInvoice.company_id == cid, match([TaxInvoice.invoice_number, TaxInvoice.client_name, TaxInvoice.po_reference], TaxInvoice.grand_total)).order_by(TaxInvoice.id.desc()).limit(5):
        out.append({"type": "Invoice", "title": f"{i.invoice_number or 'Draft'}, {i.client_name}", "amount": i.grand_total, "currency": i.currency, "path": f"/sales/invoices/{i.id}"})
    for p in db.query(ProformaInvoice).filter(ProformaInvoice.company_id == cid, match([ProformaInvoice.invoice_number, ProformaInvoice.client_name], ProformaInvoice.total_amount)).order_by(ProformaInvoice.id.desc()).limit(5):
        out.append({"type": "Proforma", "title": f"{p.invoice_number}, {p.client_name}", "amount": p.total_amount, "currency": p.currency, "path": "/sales/proforma"})
    if not scope.roles <= {"SALES"}:
        for b, v in db.query(VendorBill, Vendor).join(Vendor, Vendor.id == VendorBill.vendor_id).filter(VendorBill.company_id == cid, match([VendorBill.bill_number, Vendor.name], VendorBill.total_amount)).order_by(VendorBill.id.desc()).limit(5):
            out.append({"type": "Bill", "title": f"{b.bill_number}, {v.name}", "amount": b.total_amount, "currency": b.currency or "INR", "path": f"/purchases/bills/{b.id}"})
        for v in db.query(Vendor).filter(Vendor.company_id == cid, match([Vendor.name, Vendor.gstin])).limit(5):
            out.append({"type": "Vendor", "title": v.name, "sub": v.gstin, "path": "/purchases/vendors"})
        for r in db.query(Receipt).filter(Receipt.company_id == cid, match([Receipt.receipt_number, Receipt.bank_reference], Receipt.amount_received)).order_by(Receipt.id.desc()).limit(5):
            out.append({"type": "Money received", "title": r.receipt_number or f"Ref {r.bank_reference}", "amount": r.amount_received, "currency": "INR", "path": "/sales/received"})
    return out


HISTORY = {"tax_invoice": TaxInvoice, "vendor_bill": VendorBill, "client": Client, "contract": Contract}


@router.get("/history")
def history(entity_type: str, entity_id: int, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    """Who did what on one record. Details stay in the audit log, which needs a reviewer role."""
    model = HISTORY.get(entity_type)
    if not model:
        raise HTTPException(status_code=422, detail="No history for this kind of record")
    if entity_type == "vendor_bill" and scope.roles <= {"SALES"}:
        raise HTTPException(status_code=403, detail="No access to vendor bills")
    if not db.query(model.id).filter(model.id == entity_id, model.company_id == scope.company_id).first():
        raise HTTPException(status_code=404, detail="Record not found")
    tests = [(entity_type, str(entity_id))]
    if entity_type == "vendor_bill":
        tests += [("bill_posting_request", str(i)) for (i,) in db.query(BillPostingRequest.id).filter(BillPostingRequest.vendor_bill_id == entity_id)]
    if entity_type == "tax_invoice":
        tests += [("credit_note", str(i)) for (i,) in db.query(CreditNote.id).filter(CreditNote.tax_invoice_id == entity_id)]
    rows = []
    for kind in {k for k, _ in tests}:
        rows += db.query(AuditEvent).filter(AuditEvent.company_id == scope.company_id, AuditEvent.entity_type == kind,
                                            AuditEvent.entity_id.in_([i for k, i in tests if k == kind])).all()
    names = _names(db, {r.actor for r in rows})
    return [{"id": r.id, "action": r.action, "who": names.get(r.actor, r.actor), "at": r.created_at} for r in sorted(rows, key=lambda r: -r.id)]
