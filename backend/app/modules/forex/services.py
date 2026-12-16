from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.money import ZERO, money
from app.modules.forex.models import ExchangeRate, ForexRemittance
from app.modules.ledger.models import JournalEntry, JournalLine
from app.modules.tax_invoices.models import CreditNote

RATE_MAX_AGE_DAYS = 10


def rate_on(db: Session, company_id: int, currency: str, on: date) -> Decimal | None:
    """Stored rate for the day, else the latest earlier rate not older than RATE_MAX_AGE_DAYS (weekends/holidays)."""
    r = db.query(ExchangeRate).filter(
        ExchangeRate.company_id == company_id, ExchangeRate.currency == currency.upper(),
        ExchangeRate.rate_date <= on, ExchangeRate.rate_date >= on - timedelta(days=RATE_MAX_AGE_DAYS),
    ).order_by(ExchangeRate.rate_date.desc()).first()
    return Decimal(r.rate) if r else None


def settled_book_value(db: Session, ar_invoice_id: int) -> Decimal:
    rows = db.query(ForexRemittance).filter(ForexRemittance.ar_invoice_id == ar_invoice_id, ForexRemittance.status == "APPROVED").all()
    return sum((r.book_value for r in rows), ZERO)


def credited_book_value(db: Session, tax_invoice) -> Decimal:
    """INR that issued credit notes took off this receivable. Read from their journals, because any part that
    exceeded the open balance went to customer advances instead."""
    rows = db.query(JournalLine.credit).join(JournalEntry, JournalEntry.id == JournalLine.entry_id).join(
        CreditNote, CreditNote.journal_id == JournalEntry.id).filter(
        CreditNote.tax_invoice_id == tax_invoice.id, CreditNote.status == "ISSUED",
        JournalLine.party_type == "CLIENT", JournalLine.bill_type == "AGAINST").all()
    return sum((credit for (credit,) in rows), ZERO)


def carrying_value(db: Session, ar, tax_invoice) -> Decimal:
    """INR still on the books for this receivable: invoiced less credit notes less settled."""
    return money(tax_invoice.grand_total_base) - credited_book_value(db, tax_invoice) - settled_book_value(db, ar.id)


def book_value_for(db: Session, ar, tax_invoice, foreign_amount: Decimal) -> Decimal:
    """INR carrying value of the part of the receivable being settled. The final settlement takes the whole
    remaining INR balance so no rounding residue is left on the books."""
    if money(foreign_amount) == money(ar.outstanding_amount):
        return carrying_value(db, ar, tax_invoice)
    return money(Decimal(foreign_amount) * Decimal(tax_invoice.exchange_rate))
