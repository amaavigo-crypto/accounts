from datetime import datetime
from sqlalchemy import (
    Column, Integer, String, DateTime, ForeignKey, Text, Numeric,
    UniqueConstraint, Boolean
)
from sqlalchemy.orm import relationship
from app.database import Base


class Client(Base):
    __tablename__ = "clients"
    __table_args__ = (
        UniqueConstraint("tenant_id", "company_id", "client_code", name="uq_client_code_per_company"),
    )

    id = Column(Integer, primary_key=True, index=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False, index=True)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False, index=True)
    client_code = Column(String(50), nullable=False)
    legal_name = Column(String(200), nullable=False)
    trade_name = Column(String(200))
    country = Column(String(100), nullable=False, default="India")
    overseas_registration = Column(String(100))
    status = Column(String(30), nullable=False, default="DRAFT", index=True)
    onboarding_stage = Column(String(40), nullable=False, default="ONBOARDING")
    finance_approved_by = Column(String(150))
    finance_approved_at = Column(DateTime)
    notes = Column(Text)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    billing_profile = relationship("ClientBillingProfile", back_populates="client", uselist=False, cascade="all, delete-orphan")
    tax_profile = relationship("ClientTaxProfile", back_populates="client", uselist=False, cascade="all, delete-orphan")
    credit_terms = relationship("ClientCreditTerms", back_populates="client", uselist=False, cascade="all, delete-orphan")
    documents = relationship("ClientKYCDocument", back_populates="client", cascade="all, delete-orphan")
    tally_mapping = relationship("ClientTallyMapping", back_populates="client", uselist=False, cascade="all, delete-orphan")


class ClientBillingProfile(Base):
    __tablename__ = "client_billing_profiles"
    id = Column(Integer, primary_key=True, index=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False, unique=True, index=True)
    billing_contact_name = Column(String(150))
    billing_email = Column(String(150))
    billing_phone = Column(String(30))
    accounts_contact_name = Column(String(150))
    accounts_email = Column(String(150))
    accounts_phone = Column(String(30))
    registered_address = Column(Text)
    billing_address = Column(Text)
    service_address = Column(Text)
    city = Column(String(100))
    state = Column(String(100))
    postal_code = Column(String(20))
    address_country = Column(String(100))
    currency = Column(String(3), nullable=False, default="INR")
    invoice_frequency = Column(String(40))
    billing_cycle = Column(String(100))
    contract_reference = Column(String(150))
    purchase_order_required = Column(Boolean, nullable=False, default=False)
    client = relationship("Client", back_populates="billing_profile")


class ClientTaxProfile(Base):
    __tablename__ = "client_tax_profiles"
    id = Column(Integer, primary_key=True, index=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False, unique=True, index=True)
    gstin = Column(String(20))
    pan = Column(String(10))
    tax_treatment = Column(String(60))
    place_of_supply = Column(String(100))
    withholding_tax = Column(String(100))
    remittance_route = Column(String(150))
    export_classification = Column(String(100))
    registration_verification_status = Column(String(30), nullable=False, default="NOT_VERIFIED")
    client = relationship("Client", back_populates="tax_profile")


class ClientCreditTerms(Base):
    __tablename__ = "client_credit_terms"
    id = Column(Integer, primary_key=True, index=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False, unique=True, index=True)
    payment_terms_days = Column(Integer, nullable=False, default=30)
    credit_limit = Column(Numeric(14, 2))
    approval_status = Column(String(30), nullable=False, default="PENDING")
    approved_by = Column(String(150))
    approved_at = Column(DateTime)
    client = relationship("Client", back_populates="credit_terms")


class ClientKYCDocument(Base):
    __tablename__ = "client_kyc_documents"
    id = Column(Integer, primary_key=True, index=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False, index=True)
    document_type = Column(String(50), nullable=False)
    original_filename = Column(String(255), nullable=False)
    storage_key = Column(String(500), nullable=False)
    content_type = Column(String(100))
    file_size = Column(Integer)
    verification_status = Column(String(30), nullable=False, default="PENDING")
    uploaded_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    client = relationship("Client", back_populates="documents")


class ClientTallyMapping(Base):
    __tablename__ = "client_tally_mappings"
    id = Column(Integer, primary_key=True, index=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False, unique=True, index=True)
    tally_party_ledger = Column(String(200))
    cost_centre = Column(String(150))
    mapping_status = Column(String(30), nullable=False, default="PENDING")
    mapped_by = Column(String(150))
    mapped_at = Column(DateTime)
    client = relationship("Client", back_populates="tally_mapping")
