from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.money import ZERO, money
from app.modules.forex.models import ExchangeRate, ForexRemittance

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


def book_value_for(db: Session, ar, tax_invoice, foreign_amount: Decimal) -> Decimal:
    """INR carrying value of the part of the receivable being settled. The final settlement takes the whole
    remaining INR balance so no rounding residue is left on the books."""
    remaining_base = money(tax_invoice.grand_total_base) - settled_book_value(db, ar.id)
    if money(foreign_amount) == money(ar.outstanding_amount):
        return remaining_base
    return money(Decimal(foreign_amount) * Decimal(tax_invoice.exchange_rate))
