from datetime import date

from sqlalchemy import case, func
from sqlalchemy.orm import Session

from app.core.money import ZERO, money
from app.modules.foundation.models import Account
from app.modules.ledger.models import JournalEntry, JournalLine


def _balances(db: Session, company_id: int, start: date | None, end: date):
    q = db.query(
        JournalLine.account_id,
        func.coalesce(func.sum(JournalLine.debit), 0),
        func.coalesce(func.sum(JournalLine.credit), 0),
    ).join(JournalEntry, JournalEntry.id == JournalLine.entry_id).filter(
        JournalEntry.company_id == company_id,
        JournalEntry.status == "APPROVED",
        JournalEntry.entry_date <= end,
    )
    if start:
        q = q.filter(JournalEntry.entry_date >= start)
    return {aid: (money(d), money(c)) for aid, d, c in q.group_by(JournalLine.account_id)}


def trial_balance(db: Session, company_id: int, as_of: date):
    sums = _balances(db, company_id, None, as_of)
    accounts = db.query(Account).filter(Account.company_id == company_id).order_by(Account.code).all()
    rows, tot_d, tot_c = [], ZERO, ZERO
    for a in accounts:
        d, c = sums.get(a.id, (ZERO, ZERO))
        if d == 0 and c == 0:
            continue
        net = d - c
        rows.append({"account_id": a.id, "code": a.code, "name": a.name, "type": a.account_type,
                     "debit": net if net > 0 else ZERO, "credit": -net if net < 0 else ZERO})
        tot_d += net if net > 0 else ZERO
        tot_c += -net if net < 0 else ZERO
    return {"as_of": as_of, "rows": rows, "total_debit": tot_d, "total_credit": tot_c, "balanced": tot_d == tot_c}


def profit_and_loss(db: Session, company_id: int, start: date, end: date):
    sums = _balances(db, company_id, start, end)
    accounts = db.query(Account).filter(Account.company_id == company_id, Account.account_type.in_(["INCOME", "EXPENSE"])).order_by(Account.code)
    income, expense = [], []
    ti = te = ZERO
    for a in accounts:
        d, c = sums.get(a.id, (ZERO, ZERO))
        if a.account_type == "INCOME":
            amt = c - d
            if amt:
                income.append({"code": a.code, "name": a.name, "amount": amt}); ti += amt
        else:
            amt = d - c
            if amt:
                expense.append({"code": a.code, "name": a.name, "amount": amt}); te += amt
    return {"from": start, "to": end, "income": income, "expenses": expense,
            "total_income": ti, "total_expenses": te, "net_profit": ti - te}


def balance_sheet(db: Session, company_id: int, as_of: date, fy_start: date):
    sums = _balances(db, company_id, None, as_of)
    accounts = db.query(Account).filter(Account.company_id == company_id).order_by(Account.code).all()
    out = {"ASSET": [], "LIABILITY": [], "EQUITY": []}
    totals = {"ASSET": ZERO, "LIABILITY": ZERO, "EQUITY": ZERO}
    retained = ZERO
    for a in accounts:
        d, c = sums.get(a.id, (ZERO, ZERO))
        if a.account_type in ("INCOME", "EXPENSE"):
            retained += c - d
            continue
        amt = d - c if a.account_type == "ASSET" else c - d
        if amt:
            out[a.account_type].append({"code": a.code, "name": a.name, "amount": amt})
            totals[a.account_type] += amt
    out["EQUITY"].append({"code": "-", "name": "Profit & Loss (cumulative)", "amount": retained})
    totals["EQUITY"] += retained
    return {"as_of": as_of, "assets": out["ASSET"], "liabilities": out["LIABILITY"], "equity": out["EQUITY"],
            "total_assets": totals["ASSET"], "total_liabilities_and_equity": totals["LIABILITY"] + totals["EQUITY"],
            "balanced": totals["ASSET"] == totals["LIABILITY"] + totals["EQUITY"]}


def account_ledger(db: Session, company_id: int, account_id: int, start: date, end: date,
                   party_type: str | None = None, party_id: int | None = None):
    base = db.query(JournalLine, JournalEntry).join(JournalEntry, JournalEntry.id == JournalLine.entry_id).filter(
        JournalEntry.company_id == company_id, JournalEntry.status == "APPROVED", JournalLine.account_id == account_id)
    if party_type:
        base = base.filter(JournalLine.party_type == party_type, JournalLine.party_id == party_id)
    opening_q = base.filter(JournalEntry.entry_date < start).with_entities(
        func.coalesce(func.sum(JournalLine.debit - JournalLine.credit), 0))
    opening = money(opening_q.scalar())
    running = opening
    rows = []
    for line, entry in base.filter(JournalEntry.entry_date >= start, JournalEntry.entry_date <= end).order_by(JournalEntry.entry_date, JournalEntry.id, JournalLine.line_no):
        running += line.debit - line.credit
        rows.append({"date": entry.entry_date, "entry_id": entry.id, "entry_number": entry.entry_number,
                     "voucher_type": entry.voucher_type, "reference": entry.source_reference,
                     "narration": entry.narration, "party_ledger_name": line.party_ledger_name,
                     "debit": line.debit, "credit": line.credit, "balance": running})
    return {"account_id": account_id, "from": start, "to": end, "opening_balance": opening, "rows": rows, "closing_balance": running}


def day_book(db: Session, company_id: int, start: date, end: date):
    entries = db.query(JournalEntry).filter(
        JournalEntry.company_id == company_id, JournalEntry.status == "APPROVED",
        JournalEntry.entry_date >= start, JournalEntry.entry_date <= end,
    ).order_by(JournalEntry.entry_date, JournalEntry.id).all()
    return [{"id": e.id, "date": e.entry_date, "entry_number": e.entry_number, "voucher_type": e.voucher_type,
             "reference": e.source_reference, "narration": e.narration, "amount": e.total_amount,
             "sync_status": e.sync_status} for e in entries]
