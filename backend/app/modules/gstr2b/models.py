from datetime import datetime

from sqlalchemy import JSON, Column, Date, DateTime, ForeignKey, Integer, Numeric, String, Text

from app.database import Base


class Gstr2bImport(Base):
    """FIN-026 One uploaded GSTR-2B JSON (the portal's statement of ITC for a month)."""
    __tablename__ = "gstr2b_imports"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    period = Column(String(7), nullable=False)               # YYYY-MM
    portal_gstin = Column(String(15))
    file_hash = Column(String(64), nullable=False)
    status = Column(String(12), nullable=False, default="ACTIVE")   # ACTIVE / SUPERSEDED
    summary = Column(JSON)
    uploaded_by = Column(String(150), nullable=False)
    uploaded_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class Gstr2bInvoice(Base):
    __tablename__ = "gstr2b_invoices"

    id = Column(Integer, primary_key=True)
    import_id = Column(Integer, ForeignKey("gstr2b_imports.id", ondelete="CASCADE"), nullable=False, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    supplier_gstin = Column(String(15), nullable=False)
    supplier_name = Column(String(200))
    doc_type = Column(String(10), nullable=False, default="INV")   # INV / CREDIT_NOTE / DEBIT_NOTE
    doc_no = Column(String(60), nullable=False)
    doc_date = Column(Date)
    taxable = Column(Numeric(16, 2), nullable=False, default=0)
    igst = Column(Numeric(16, 2), nullable=False, default=0)
    cgst = Column(Numeric(16, 2), nullable=False, default=0)
    sgst = Column(Numeric(16, 2), nullable=False, default=0)
    cess = Column(Numeric(16, 2), nullable=False, default=0)
    itc_available = Column(String(1), nullable=False, default="Y")
    reverse_charge = Column(String(1), nullable=False, default="N")
    match_status = Column(String(20), nullable=False, default="MISSING_IN_BOOKS", index=True)
    # MATCHED / AMOUNT_MISMATCH / PROBABLE / MISSING_IN_BOOKS / REVIEW (credit/debit notes)
    vendor_bill_id = Column(Integer, ForeignKey("vendor_bills.id"))
    note = Column(Text)
    resolution = Column(String(10))                          # ACCEPTED / IGNORED / DISPUTED
    resolution_note = Column(Text)
    resolved_by = Column(String(150))
