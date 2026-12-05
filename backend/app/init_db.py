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

print("Database tables created/updated successfully!")
