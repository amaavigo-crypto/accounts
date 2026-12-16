from datetime import datetime

from sqlalchemy import Column, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint

from app.database import Base


class ExchangeRate(Base):
    """INR per 1 unit of foreign currency, one rate per company/currency/day."""
    __tablename__ = "exchange_rates"
    __table_args__ = (UniqueConstraint("company_id", "currency", "rate_date", name="uq_exchange_rate_day"),)

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    currency = Column(String(3), nullable=False)
    rate_date = Column(Date, nullable=False)
    rate = Column(Numeric(14, 6), nullable=False)
    source = Column(String(100))                      # e.g. "RBI reference rate", "bank TT buying rate"
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class ForexRemittance(Base):
    """FIN-023 Foreign inward remittance: INR credit against a foreign-currency invoice.
    Realised exchange gain/loss = INR actually realised - carrying value of the receivable."""
    __tablename__ = "forex_remittances"
    __table_args__ = (
        UniqueConstraint("company_id", "bank_reference", name="uq_forex_bank_ref"),
        UniqueConstraint("company_id", "idempotency_key", name="uq_forex_idem"),
    )

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False, index=True)
    ar_invoice_id = Column(Integer, ForeignKey("ar_invoices.id"), nullable=False, index=True)
    idempotency_key = Column(String(120), nullable=False)
    receipt_number = Column(String(40))
    receipt_date = Column(Date, nullable=False)
    bank_account_id = Column(Integer, ForeignKey("accounts.id"), nullable=False)
    bank_reference = Column(String(100), nullable=False)
    currency = Column(String(3), nullable=False)
    foreign_amount = Column(Numeric(16, 2), nullable=False)      # invoice-currency amount this remittance settles
    inr_received = Column(Numeric(16, 2), nullable=False)        # actual INR credited by the bank
    bank_charges = Column(Numeric(16, 2), nullable=False, default=0)   # INR deducted by the bank
    book_value = Column(Numeric(16, 2), nullable=False, default=0)     # INR carrying value of what is settled (set at approval)
    fx_difference = Column(Numeric(16, 2), nullable=False, default=0)  # + gain / - loss (set at approval)
    effective_rate = Column(Numeric(14, 6))                      # (INR received + charges) / foreign amount
    firc_number = Column(String(60))
    firc_date = Column(Date)
    purpose_code = Column(String(10))
    notes = Column(Text)
    status = Column(String(20), nullable=False, default="PENDING_APPROVAL", index=True)
    journal_id = Column(Integer, ForeignKey("journal_entries.id"))
    created_by = Column(String(150), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    approved_by = Column(String(150))
    approved_at = Column(DateTime)
