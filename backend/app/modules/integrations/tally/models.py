from datetime import datetime

from sqlalchemy import JSON, Boolean, Column, DateTime, ForeignKey, Integer, String, Text

from app.database import Base


class TallyConnector(Base):
    """A Windows-side connector that polls for jobs over an outbound connection.
    Tally's port 9000 is never exposed to the internet."""
    __tablename__ = "tally_connectors"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False, index=True)
    name = Column(String(100), nullable=False)
    token_hash = Column(String(64), nullable=False, unique=True)
    is_active = Column(Boolean, nullable=False, default=True)
    last_seen_at = Column(DateTime)
    tally_version = Column(String(60))
    created_by = Column(String(150))
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class TallyOutbox(Base):
    """Transactional outbox: written in the same DB transaction as the journal.

    QUEUED -> SENT (claimed by connector) -> VERIFIED
                                         -> FAILED  (Tally rejected; nothing created)
                                         -> UNCERTAIN (timeout / lost response) -> reconcile before retry
                                         -> REVIEW  (read-back mismatch / manual edit)
    """
    __tablename__ = "tally_outbox"

    id = Column(Integer, primary_key=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    journal_id = Column(Integer, ForeignKey("journal_entries.id"), nullable=False, unique=True)
    external_reference = Column(String(80), nullable=False, unique=True)
    tally_company_name = Column(String(200), nullable=False)
    voucher_type = Column(String(30), nullable=False)
    payload = Column(JSON, nullable=False)      # canonical transaction contract
    request_xml = Column(Text, nullable=False)
    status = Column(String(20), nullable=False, default="QUEUED", index=True)
    attempts = Column(Integer, nullable=False, default=0)
    claimed_by = Column(Integer, ForeignKey("tally_connectors.id"))
    claimed_at = Column(DateTime)
    last_response = Column(Text)
    last_error = Column(Text)
    tally_voucher_number = Column(String(60))
    tally_master_id = Column(String(60))
    tally_guid = Column(String(120))
    verified_at = Column(DateTime)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)
