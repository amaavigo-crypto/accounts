from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.deps import Scope
from app.core.money import ZERO, money
from app.modules.foundation.services import ensure_period_open, next_number, now, scoped_account
from app.modules.ledger.models import JournalEntry, JournalLine


@dataclass
class Line:
    account_id: int
    debit: Decimal = ZERO
    credit: Decimal = ZERO
    party_type: str | None = None
    party_id: int | None = None
    party_ledger_name: str | None = None
    bill_reference: str | None = None
    bill_type: str | None = None
    cost_centre: str | None = None
    memo: str | None = None


def build_journal(db: Session, scope: Scope, *, entry_date: date, lines: list[Line], voucher_type: str,
                  source_type: str, idempotency_key: str, source_id: int | None = None,
                  source_reference: str | None = None, narration: str | None = None,
                  currency: str = "INR", exchange_rate=1, status: str = "PENDING_APPROVAL",
                  approved_by: str | None = None) -> JournalEntry:
    """Validates and stores a journal. Does not commit.

    Rejects: unknown/inactive/foreign-company accounts, negative or two-sided
    lines, unbalanced totals, locked periods. Returns the existing journal if
    the idempotency key was already used (duplicate workflow execution).
    """
    existing = db.query(JournalEntry).filter(
        JournalEntry.company_id == scope.company_id, JournalEntry.idempotency_key == idempotency_key
    ).first()
    if existing:
        return existing

    ensure_period_open(db, scope, entry_date)
    clean = []
    for ln in lines:
        d, c = money(ln.debit), money(ln.credit)
        if d < 0 or c < 0:
            raise HTTPException(status_code=422, detail="Journal amounts cannot be negative")
        if d == 0 and c == 0:
            continue
        if d > 0 and c > 0:
            raise HTTPException(status_code=422, detail="A line cannot have both debit and credit")
        scoped_account(db, scope, ln.account_id)
        clean.append((ln, d, c))
    if len(clean) < 2:
        raise HTTPException(status_code=422, detail="A journal needs at least two non-zero lines")
    total_dr = sum((d for _, d, _ in clean), ZERO)
    total_cr = sum((c for _, _, c in clean), ZERO)
    if total_dr != total_cr:
        raise HTTPException(status_code=422, detail=f"Unbalanced journal: debit {total_dr} != credit {total_cr}")

    entry = JournalEntry(
        tenant_id=scope.tenant_id, company_id=scope.company_id, entry_date=entry_date,
        voucher_type=voucher_type, source_type=source_type, source_id=source_id,
        source_reference=source_reference, idempotency_key=idempotency_key, narration=narration,
        currency=currency, exchange_rate=exchange_rate, total_amount=total_dr, status=status,
        created_by=scope.actor,
    )
    if status == "APPROVED":
        entry.approved_by = approved_by or scope.actor
        entry.approved_at = now()
        entry.entry_number = next_number(db, scope, "JOURNAL", entry_date)
    for i, (ln, d, c) in enumerate(clean, start=1):
        entry.lines.append(JournalLine(
            company_id=scope.company_id, line_no=i, account_id=ln.account_id, debit=d, credit=c,
            party_type=ln.party_type, party_id=ln.party_id, party_ledger_name=ln.party_ledger_name,
            bill_reference=ln.bill_reference, bill_type=ln.bill_type, cost_centre=ln.cost_centre, memo=ln.memo,
        ))
    try:
        with db.begin_nested():
            db.add(entry)
            db.flush()
    except IntegrityError:
        existing = db.query(JournalEntry).filter(
            JournalEntry.company_id == scope.company_id, JournalEntry.idempotency_key == idempotency_key
        ).first()
        if existing:
            return existing
        raise
    audit(db, scope, "JOURNAL_CREATED", "journal", entry.id,
          {"source": source_type, "source_id": source_id, "total": total_dr, "status": status})
    if status == "APPROVED":
        from app.modules.integrations.tally.services import enqueue_journal
        enqueue_journal(db, scope, entry)
    return entry


def approve_journal(db: Session, scope: Scope, entry: JournalEntry) -> JournalEntry:
    from app.modules.foundation.services import check_approval
    from app.modules.integrations.tally.services import enqueue_journal

    if entry.status != "PENDING_APPROVAL":
        raise HTTPException(status_code=409, detail=f"Journal is {entry.status}")
    check_approval(db, scope, "JOURNAL", entry.total_amount, entry.created_by)
    ensure_period_open(db, scope, entry.entry_date)
    entry.status = "APPROVED"
    entry.approved_by = scope.actor
    entry.approved_at = now()
    entry.entry_number = next_number(db, scope, "JOURNAL", entry.entry_date)
    audit(db, scope, "JOURNAL_APPROVED", "journal", entry.id)
    enqueue_journal(db, scope, entry)
    if entry.source_type == "BANK_STATEMENT":
        from app.modules.banking.routes import link_posted_journal
        link_posted_journal(db, entry)
    return entry


def reverse_journal(db: Session, scope: Scope, entry: JournalEntry, reversal_date: date, reason: str) -> JournalEntry:
    if entry.status != "APPROVED":
        raise HTTPException(status_code=409, detail="Only approved journals can be reversed")
    if entry.reversed_by_id:
        raise HTTPException(status_code=409, detail="Journal already reversed")
    if entry.reversal_of_id:
        raise HTTPException(status_code=409, detail="A reversal cannot itself be reversed; post a new journal")
    lines = [Line(account_id=l.account_id, debit=l.credit, credit=l.debit, party_type=l.party_type,
                  party_id=l.party_id, party_ledger_name=l.party_ledger_name, bill_reference=l.bill_reference,
                  bill_type="AGAINST" if l.bill_reference else None, cost_centre=l.cost_centre,
                  memo=f"Reversal of line {l.line_no}") for l in entry.lines]
    rev = build_journal(db, scope, entry_date=reversal_date, lines=lines, voucher_type="Journal",
                        source_type="REVERSAL", source_id=entry.id, source_reference=entry.entry_number,
                        idempotency_key=f"REVERSAL:{entry.id}", narration=f"Reversal of {entry.entry_number}: {reason}",
                        status="APPROVED", approved_by=scope.actor)
    rev.reversal_of_id = entry.id
    entry.reversed_by_id = rev.id
    audit(db, scope, "JOURNAL_REVERSED", "journal", entry.id, {"reversal_id": rev.id, "reason": reason})
    return rev


def serialize_journal(e: JournalEntry) -> dict:
    return {
        "id": e.id, "entry_number": e.entry_number, "entry_date": e.entry_date, "voucher_type": e.voucher_type,
        "source_type": e.source_type, "source_id": e.source_id, "source_reference": e.source_reference,
        "narration": e.narration, "currency": e.currency, "exchange_rate": e.exchange_rate,
        "total_amount": e.total_amount, "status": e.status, "sync_status": e.sync_status,
        "reversal_of_id": e.reversal_of_id, "reversed_by_id": e.reversed_by_id,
        "created_by": e.created_by, "approved_by": e.approved_by, "approved_at": e.approved_at,
        "lines": [
            {"line_no": l.line_no, "account_id": l.account_id,
             "account_code": l.account.code if l.account else None,
             "account_name": l.account.name if l.account else None,
             "debit": l.debit, "credit": l.credit, "party_type": l.party_type, "party_id": l.party_id,
             "party_ledger_name": l.party_ledger_name, "bill_reference": l.bill_reference,
             "bill_type": l.bill_type, "cost_centre": l.cost_centre, "memo": l.memo}
            for l in e.lines
        ],
    }
