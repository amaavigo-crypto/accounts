import csv
import hashlib
import io
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.deps import Scope, get_scope, require_roles
from app.core.money import ZERO, money
from app.database import get_db
from app.modules.banking.models import BankStatementLine
from app.modules.foundation.services import account_by_role, scoped_account
from app.modules.ledger.models import JournalEntry, JournalLine
from app.modules.ledger.services import Line, build_journal

router = APIRouter(prefix="/api/banking", tags=["Bank Reconciliation"])

DATE_FORMATS = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d/%m/%y", "%d-%b-%Y", "%d %b %Y")


def _date(v: str) -> date:
    for f in DATE_FORMATS:
        try:
            return datetime.strptime(v.strip(), f).date()
        except ValueError:
            pass
    raise HTTPException(status_code=422, detail=f"Unrecognised date '{v}'")


def _amt(v) -> Decimal:
    v = (v or "").replace(",", "").strip()
    if not v:
        return ZERO
    try:
        return money(v)
    except InvalidOperation:
        raise HTTPException(status_code=422, detail=f"Bad amount '{v}'")


def ser(l: BankStatementLine):
    return {f: getattr(l, f) for f in ["id", "bank_account_id", "import_batch", "txn_date", "description", "reference",
                                        "withdrawal", "deposit", "balance", "status", "match_method", "journal_line_id",
                                        "matched_by", "matched_at"]}


def _bank(db, scope, account_id):
    acc = scoped_account(db, scope, account_id)
    if not acc.is_bank:
        raise HTTPException(status_code=422, detail="Not a bank account")
    return acc


@router.post("/statements/import", status_code=201)
async def import_statement(bank_account_id: int = Form(...), file: UploadFile = File(...),
                           date_col: str = Form("date"), description_col: str = Form("description"),
                           reference_col: str = Form("reference"), withdrawal_col: str = Form("withdrawal"),
                           deposit_col: str = Form("deposit"), balance_col: str = Form("balance"),
                           scope: Scope = Depends(require_roles("ACCOUNTS", "FINANCE_REVIEWER")), db: Session = Depends(get_db)):
    """CSV import. Column names are configurable per bank format. Duplicate lines are skipped."""
    _bank(db, scope, bank_account_id)
    raw = (await file.read()).decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(raw))
    headers = {h.strip().lower(): h for h in (reader.fieldnames or [])}
    for col in (date_col, withdrawal_col, deposit_col):
        if col.lower() not in headers:
            raise HTTPException(status_code=422, detail=f"Column '{col}' not found. Columns: {list(headers)}")
    g = lambda row, col: (row.get(headers.get(col.lower(), ""), "") or "").strip()  # noqa: E731
    batch, added, skipped = uuid.uuid4().hex[:12], 0, 0
    for n, row in enumerate(reader, start=2):
        if not g(row, date_col):
            continue
        d, w, dep = _date(g(row, date_col)), _amt(g(row, withdrawal_col)), _amt(g(row, deposit_col))
        if (w and dep) or (not w and not dep):
            raise HTTPException(status_code=422, detail=f"Row {n}: exactly one of withdrawal/deposit must be set")
        desc, ref = g(row, description_col), g(row, reference_col)
        bal = _amt(g(row, balance_col)) if g(row, balance_col) else None
        h = hashlib.sha256(f"{d}|{desc}|{ref}|{w}|{dep}|{bal}".encode()).hexdigest()
        if db.query(BankStatementLine).filter(BankStatementLine.company_id == scope.company_id,
                                              BankStatementLine.bank_account_id == bank_account_id,
                                              BankStatementLine.line_hash == h).first():
            skipped += 1
            continue
        db.add(BankStatementLine(tenant_id=scope.tenant_id, company_id=scope.company_id, bank_account_id=bank_account_id,
                                 import_batch=batch, line_hash=h, txn_date=d, description=desc[:500], reference=ref[:120] or None,
                                 withdrawal=w, deposit=dep, balance=bal))
        added += 1
    audit(db, scope, "BANK_STATEMENT_IMPORTED", "bank_statement", batch, {"added": added, "skipped": skipped})
    db.commit()
    return {"import_batch": batch, "added": added, "skipped_duplicates": skipped}


def _matched_line_ids(db, company_id):
    return {i for (i,) in db.query(BankStatementLine.journal_line_id).filter(
        BankStatementLine.company_id == company_id, BankStatementLine.journal_line_id.isnot(None))}


def _candidates(db, scope, line: BankStatementLine, taken: set):
    """Book entries on this bank account, same direction and amount, not yet reconciled."""
    amount = line.deposit or line.withdrawal
    side = JournalLine.debit if line.deposit else JournalLine.credit
    rows = db.query(JournalLine, JournalEntry).join(JournalEntry, JournalEntry.id == JournalLine.entry_id).filter(
        JournalEntry.company_id == scope.company_id, JournalEntry.status == "APPROVED",
        JournalLine.account_id == line.bank_account_id, side == amount,
        JournalEntry.entry_date >= line.txn_date - timedelta(days=10),
        JournalEntry.entry_date <= line.txn_date + timedelta(days=10)).all()
    return [(jl, je) for jl, je in rows if jl.id not in taken]


@router.post("/reconcile/auto")
def auto_match(bank_account_id: int, scope: Scope = Depends(require_roles("ACCOUNTS", "FINANCE_REVIEWER")), db: Session = Depends(get_db)):
    """Deterministic suggestions only (doc FIN-016 priorities 1-4). A reviewer confirms each match."""
    _bank(db, scope, bank_account_id)
    taken = _matched_line_ids(db, scope.company_id)
    lines = db.query(BankStatementLine).filter(BankStatementLine.company_id == scope.company_id,
                                               BankStatementLine.bank_account_id == bank_account_id,
                                               BankStatementLine.status == "UNMATCHED").order_by(BankStatementLine.txn_date).all()
    suggested = 0
    for line in lines:
        cands = _candidates(db, scope, line, taken)
        text = f"{line.reference or ''} {line.description or ''}".upper()
        by_ref = [(jl, je) for jl, je in cands if (je.source_reference and je.source_reference.upper() in text)
                  or (jl.memo and jl.memo.upper().replace("UTR ", "") in text and len(jl.memo) > 6)]
        pick, method = None, None
        if len(by_ref) == 1:
            pick, method = by_ref[0], "REFERENCE"
        else:
            same_day = [(jl, je) for jl, je in cands if abs((je.entry_date - line.txn_date).days) <= 3]
            if len(same_day) == 1:
                pick, method = same_day[0], "AMOUNT_DATE"
        if pick:
            line.journal_line_id, line.status, line.match_method = pick[0].id, "SUGGESTED", method
            taken.add(pick[0].id)
            suggested += 1
    db.commit()
    return {"suggested": suggested, "unmatched_remaining": len(lines) - suggested}


class ManualMatch(BaseModel):
    journal_line_id: int


@router.post("/lines/{line_id}/match")
def manual_match(line_id: int, data: ManualMatch, scope: Scope = Depends(require_roles("ACCOUNTS", "FINANCE_REVIEWER")), db: Session = Depends(get_db)):
    line = db.query(BankStatementLine).filter(BankStatementLine.id == line_id, BankStatementLine.company_id == scope.company_id).with_for_update().first()
    if not line or line.status == "MATCHED":
        raise HTTPException(status_code=404, detail="Unmatched line not found")
    jl = db.query(JournalLine).join(JournalEntry).filter(JournalLine.id == data.journal_line_id, JournalEntry.company_id == scope.company_id,
                                                         JournalEntry.status == "APPROVED").first()
    if not jl or jl.account_id != line.bank_account_id:
        raise HTTPException(status_code=422, detail="Journal line must be an approved entry on this bank account")
    if (line.deposit and jl.debit != line.deposit) or (line.withdrawal and jl.credit != line.withdrawal):
        raise HTTPException(status_code=422, detail="Amount/direction differs; post the difference (charges, TDS) first")
    if data.journal_line_id in _matched_line_ids(db, scope.company_id):
        raise HTTPException(status_code=409, detail="Journal line already reconciled")
    line.journal_line_id, line.status, line.match_method = jl.id, "SUGGESTED", "MANUAL"
    db.commit()
    return ser(line)


class PostLineIn(BaseModel):
    kind: str = Field(pattern="^(BANK_CHARGES|SUSPENSE|ACCOUNT)$")
    account_id: Optional[int] = None      # needed when kind is ACCOUNT
    memo: Optional[str] = Field(default=None, max_length=255)


@router.post("/lines/{line_id}/post", status_code=201)
def post_line(line_id: int, data: PostLineIn, scope: Scope = Depends(require_roles("ACCOUNTS", "FINANCE_REVIEWER")), db: Session = Depends(get_db)):
    """Creates the missing book entry for a statement line nothing matched (bank charges, interest, an unknown receipt).
    The journal waits for a different approver. Once approved it is linked to this line as a suggested match for confirmation."""
    line = db.query(BankStatementLine).filter(BankStatementLine.id == line_id, BankStatementLine.company_id == scope.company_id).with_for_update().first()
    if not line or line.status != "UNMATCHED":
        raise HTTPException(status_code=404, detail="Unmatched line not found")
    live = db.query(JournalEntry).filter(JournalEntry.company_id == scope.company_id, JournalEntry.source_type == "BANK_STATEMENT",
                                         JournalEntry.source_id == line.id, JournalEntry.status.in_(["PENDING_APPROVAL", "APPROVED"])).first()
    if live:
        raise HTTPException(status_code=409, detail="A book entry for this line is already waiting for approval or approved")
    if data.kind == "ACCOUNT":
        if not data.account_id:
            raise HTTPException(status_code=422, detail="Choose the account")
        counter = scoped_account(db, scope, data.account_id)
        if counter.id == line.bank_account_id:
            raise HTTPException(status_code=422, detail="The other side cannot be the bank account itself")
    else:
        counter = account_by_role(db, scope, data.kind)
    amount = line.deposit or line.withdrawal
    memo = data.memo or (line.description or "")[:255]
    bank_line = Line(account_id=line.bank_account_id, debit=amount if line.deposit else ZERO, credit=ZERO if line.deposit else amount, memo=line.reference)
    other = Line(account_id=counter.id, debit=ZERO if line.deposit else amount, credit=amount if line.deposit else ZERO, memo=memo)
    tries = db.query(JournalEntry).filter(JournalEntry.company_id == scope.company_id, JournalEntry.source_type == "BANK_STATEMENT",
                                          JournalEntry.source_id == line.id).count()
    entry = build_journal(db, scope, entry_date=line.txn_date, lines=[bank_line, other], voucher_type="Receipt" if line.deposit else "Payment",
                          source_type="BANK_STATEMENT", source_id=line.id, source_reference=line.reference,
                          idempotency_key=f"BANK_STATEMENT:{line.id}:{tries}", narration=f"Bank statement line: {memo}")
    audit(db, scope, "BANK_LINE_POSTED", "bank_statement_line", line.id, {"journal_id": entry.id, "kind": data.kind, "amount": amount})
    db.commit()
    return {"journal_id": entry.id, "status": entry.status, "line": ser(line)}


def link_posted_journal(db, entry: JournalEntry):
    """Called when a BANK_STATEMENT journal is approved: ties it to its statement line, ready for the reviewer's confirm."""
    line = db.query(BankStatementLine).filter(BankStatementLine.id == entry.source_id, BankStatementLine.company_id == entry.company_id).with_for_update().first()
    if not line or line.status != "UNMATCHED":
        return
    jl = next((l for l in entry.lines if l.account_id == line.bank_account_id), None)
    if jl:
        line.journal_line_id, line.status, line.match_method = jl.id, "SUGGESTED", "POSTED"


@router.post("/lines/{line_id}/confirm")
def confirm(line_id: int, scope: Scope = Depends(require_roles("FINANCE_REVIEWER", "APPROVER")), db: Session = Depends(get_db)):
    line = db.query(BankStatementLine).filter(BankStatementLine.id == line_id, BankStatementLine.company_id == scope.company_id).with_for_update().first()
    if not line or line.status != "SUGGESTED":
        raise HTTPException(status_code=404, detail="Suggested line not found")
    line.status, line.matched_by, line.matched_at = "MATCHED", scope.actor, datetime.utcnow()
    audit(db, scope, "BANK_LINE_MATCHED", "bank_statement_line", line.id, {"journal_line_id": line.journal_line_id, "method": line.match_method})
    db.commit()
    return ser(line)


@router.post("/lines/{line_id}/unmatch")
def unmatch(line_id: int, scope: Scope = Depends(require_roles("FINANCE_REVIEWER", "APPROVER")), db: Session = Depends(get_db)):
    line = db.query(BankStatementLine).filter(BankStatementLine.id == line_id, BankStatementLine.company_id == scope.company_id).with_for_update().first()
    if not line or line.status == "UNMATCHED":
        raise HTTPException(status_code=404, detail="Matched line not found")
    audit(db, scope, "BANK_LINE_UNMATCHED", "bank_statement_line", line.id, {"journal_line_id": line.journal_line_id})
    line.journal_line_id, line.status, line.match_method, line.matched_by, line.matched_at = None, "UNMATCHED", None, None, None
    db.commit()
    return ser(line)


@router.get("/lines")
def lines(bank_account_id: int, status: Optional[str] = None, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    q = db.query(BankStatementLine).filter(BankStatementLine.company_id == scope.company_id, BankStatementLine.bank_account_id == bank_account_id)
    if status:
        q = q.filter(BankStatementLine.status == status)
    return [ser(l) for l in q.order_by(BankStatementLine.txn_date, BankStatementLine.id)]


@router.get("/reconciliation-summary")
def summary(bank_account_id: int, as_of: Optional[date] = None, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    as_of = as_of or date.today()
    _bank(db, scope, bank_account_id)
    book = money(db.query(func.coalesce(func.sum(JournalLine.debit - JournalLine.credit), 0)).join(JournalEntry).filter(
        JournalEntry.company_id == scope.company_id, JournalEntry.status == "APPROVED", JournalLine.account_id == bank_account_id,
        JournalEntry.entry_date <= as_of).scalar())
    last = db.query(BankStatementLine).filter(BankStatementLine.company_id == scope.company_id, BankStatementLine.bank_account_id == bank_account_id,
                                              BankStatementLine.txn_date <= as_of, BankStatementLine.balance.isnot(None)).order_by(
        BankStatementLine.txn_date.desc(), BankStatementLine.id.desc()).first()
    taken = {i for (i,) in db.query(BankStatementLine.journal_line_id).filter(
        BankStatementLine.company_id == scope.company_id, BankStatementLine.status == "MATCHED")}
    book_unreconciled = db.query(JournalLine, JournalEntry).join(JournalEntry).filter(
        JournalEntry.company_id == scope.company_id, JournalEntry.status == "APPROVED", JournalLine.account_id == bank_account_id,
        JournalEntry.entry_date <= as_of).all()
    pending_book = [{"journal_line_id": jl.id, "date": je.entry_date, "reference": je.source_reference, "debit": jl.debit, "credit": jl.credit}
                    for jl, je in book_unreconciled if jl.id not in taken]
    pending_bank = db.query(BankStatementLine).filter(BankStatementLine.company_id == scope.company_id,
                                                      BankStatementLine.bank_account_id == bank_account_id,
                                                      BankStatementLine.txn_date <= as_of, BankStatementLine.status != "MATCHED").all()
    return {"as_of": as_of, "book_balance": book, "statement_balance": last.balance if last else None,
            "book_items_not_in_statement": pending_book, "statement_items_not_in_books": [ser(l) for l in pending_bank]}
