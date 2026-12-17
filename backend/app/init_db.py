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
        ALTER TABLE proforma_invoice_lines
        ADD COLUMN IF NOT EXISTS service_item_id INTEGER REFERENCES service_items(id),
        ADD COLUMN IF NOT EXISTS sac VARCHAR(10),
        ADD COLUMN IF NOT EXISTS gst_rule_code VARCHAR(40)
    """))
    connection.execute(text("""
        ALTER TABLE companies
        ADD COLUMN IF NOT EXISTS city VARCHAR(100),
        ADD COLUMN IF NOT EXISTS pincode VARCHAR(6),
        ADD COLUMN IF NOT EXISTS solo_approval BOOLEAN NOT NULL DEFAULT FALSE
    """))
    connection.execute(text("""
        ALTER TABLE tax_invoices
        ADD COLUMN IF NOT EXISTS irn_mode VARCHAR(10)
    """))
    connection.execute(text("""
        ALTER TABLE service_items
        ADD COLUMN IF NOT EXISTS default_rate NUMERIC(14, 2)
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

with engine.begin() as connection:
    # v3: rule/OCR invoice reading replaces the old AI extraction columns
    connection.execute(text("""
        ALTER TABLE invoice_documents
        ADD COLUMN IF NOT EXISTS file_hash VARCHAR(64),
        ADD COLUMN IF NOT EXISTS page_count INTEGER,
        ADD COLUMN IF NOT EXISTS uploaded_by VARCHAR(150),
        ADD COLUMN IF NOT EXISTS extraction_method VARCHAR(10),
        ADD COLUMN IF NOT EXISTS ocr_page_count INTEGER DEFAULT 0,
        ADD COLUMN IF NOT EXISTS page_words JSON,
        ADD COLUMN IF NOT EXISTS sensitive_boxes JSON,
        ADD COLUMN IF NOT EXISTS extracted_fields JSON,
        ADD COLUMN IF NOT EXISTS template_id INTEGER REFERENCES invoice_vendor_templates(id),
        ADD COLUMN IF NOT EXISTS processing_started_at TIMESTAMP,
        ADD COLUMN IF NOT EXISTS discard_reason TEXT,
        DROP COLUMN IF EXISTS ai_extracted_data,
        DROP COLUMN IF EXISTS ai_extraction_status,
        DROP COLUMN IF EXISTS ai_extracted_at,
        DROP COLUMN IF EXISTS ai_extraction_error,
        DROP COLUMN IF EXISTS ai_extraction_model
    """))
    connection.execute(text("CREATE INDEX IF NOT EXISTS ix_invoice_documents_file_hash ON invoice_documents (file_hash)"))
    # old pipeline states -> new ones; old documents get re-read by the new engine
    connection.execute(text("""
        UPDATE invoice_documents SET review_status = CASE
            WHEN approved_vendor_bill_id IS NOT NULL THEN 'BILL_CREATED' ELSE 'PENDING' END
        WHERE review_status NOT IN ('PENDING', 'BILL_CREATED', 'DISCARDED')
    """))
    connection.execute(text("""
        UPDATE invoice_documents SET automation_status = 'QUEUED'
        WHERE review_status = 'PENDING' AND automation_status NOT IN ('READY', 'FAILED', 'QUEUED')
    """))

print("Database tables created/updated successfully!")

with engine.begin() as connection:
    # Gap fixes: TDS challans now post to the ledger
    connection.execute(text("""
        ALTER TABLE tds_challans
        ADD COLUMN IF NOT EXISTS journal_id INTEGER REFERENCES journal_entries(id)
    """))
