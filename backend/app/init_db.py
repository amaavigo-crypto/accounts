from sqlalchemy import text
from app.database import engine, Base
from app import models_registry

# Create any missing tables first.
Base.metadata.create_all(bind=engine)

# Keep an earlier MVP clients table compatible with the expanded FIN-003 model.
with engine.begin() as connection:
    connection.execute(text("""
        ALTER TABLE proforma_invoices
        ADD COLUMN IF NOT EXISTS submitted_by VARCHAR(150),
        ADD COLUMN IF NOT EXISTS submitted_at TIMESTAMP,
        ADD COLUMN IF NOT EXISTS approved_by VARCHAR(150),
        ADD COLUMN IF NOT EXISTS approved_at TIMESTAMP,
        ADD COLUMN IF NOT EXISTS rejected_by VARCHAR(150),
        ADD COLUMN IF NOT EXISTS rejected_at TIMESTAMP,
        ADD COLUMN IF NOT EXISTS rejection_reason TEXT,
        ADD COLUMN IF NOT EXISTS issued_by VARCHAR(150),
        ADD COLUMN IF NOT EXISTS issued_at TIMESTAMP
    """))
    connection.execute(text("""
        ALTER TABLE clients
        ADD COLUMN IF NOT EXISTS trade_name VARCHAR(200),
        ADD COLUMN IF NOT EXISTS country VARCHAR(100) NOT NULL DEFAULT 'India',
        ADD COLUMN IF NOT EXISTS overseas_registration VARCHAR(100),
        ADD COLUMN IF NOT EXISTS onboarding_stage VARCHAR(40) NOT NULL DEFAULT 'ONBOARDING',
        ADD COLUMN IF NOT EXISTS finance_approved_by VARCHAR(150),
        ADD COLUMN IF NOT EXISTS finance_approved_at TIMESTAMP
    """))

with engine.begin() as connection:
    connection.execute(text("""
        ALTER TABLE ar_reminder_logs
        ADD COLUMN IF NOT EXISTS approved_by VARCHAR(150),
        ADD COLUMN IF NOT EXISTS approved_at TIMESTAMP,
        ADD COLUMN IF NOT EXISTS rejected_by VARCHAR(150),
        ADD COLUMN IF NOT EXISTS rejected_at TIMESTAMP,
        ADD COLUMN IF NOT EXISTS rejection_reason TEXT,
        ADD COLUMN IF NOT EXISTS sent_at TIMESTAMP,
        ADD COLUMN IF NOT EXISTS send_error TEXT
    """))

with engine.begin() as connection:
    # v2: company legal/tax configuration, party ledgers, posting links
    connection.execute(text("""
        ALTER TABLE companies
        ADD COLUMN IF NOT EXISTS code VARCHAR(10),
        ADD COLUMN IF NOT EXISTS legal_name VARCHAR(200),
        ADD COLUMN IF NOT EXISTS entity_type VARCHAR(20),
        ADD COLUMN IF NOT EXISTS pan VARCHAR(10),
        ADD COLUMN IF NOT EXISTS tan VARCHAR(10),
        ADD COLUMN IF NOT EXISTS cin_llpin VARCHAR(30),
        ADD COLUMN IF NOT EXISTS state_code VARCHAR(2),
        ADD COLUMN IF NOT EXISTS registered_address TEXT,
        ADD COLUMN IF NOT EXISTS base_currency VARCHAR(3) NOT NULL DEFAULT 'INR',
        ADD COLUMN IF NOT EXISTS einvoice_applicable BOOLEAN NOT NULL DEFAULT FALSE,
        ADD COLUMN IF NOT EXISTS lut_number VARCHAR(60),
        ADD COLUMN IF NOT EXISTS lut_valid_from DATE,
        ADD COLUMN IF NOT EXISTS lut_valid_to DATE,
        ADD COLUMN IF NOT EXISTS tally_company_name VARCHAR(200),
        ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT TRUE
    """))
    connection.execute(text("""
        ALTER TABLE vendors
        ADD COLUMN IF NOT EXISTS pan VARCHAR(10),
        ADD COLUMN IF NOT EXISTS state_code VARCHAR(2),
        ADD COLUMN IF NOT EXISTS tally_ledger_name VARCHAR(200)
    """))
    connection.execute(text("""
        ALTER TABLE vendor_bills
        ADD COLUMN IF NOT EXISTS tds_amount NUMERIC(14, 2) NOT NULL DEFAULT 0,
        ADD COLUMN IF NOT EXISTS journal_id INTEGER REFERENCES journal_entries(id)
    """))
    connection.execute(text("""
        ALTER TABLE vendor_payments
        ADD COLUMN IF NOT EXISTS journal_id INTEGER REFERENCES journal_entries(id)
    """))

print("Database tables created/updated successfully!")
