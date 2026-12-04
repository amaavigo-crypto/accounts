from datetime import datetime
from sqlalchemy import Column, Integer, String, DateTime, ForeignKey, Text, Numeric, UniqueConstraint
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
    display_name = Column(String(200), nullable=True)
    email = Column(String(150), nullable=True)
    phone = Column(String(30), nullable=True)
    website = Column(String(200), nullable=True)
    gstin = Column(String(20), nullable=True)
    pan = Column(String(10), nullable=True)
    registration_number = Column(String(100), nullable=True)

    billing_address = Column(Text, nullable=True)
    billing_city = Column(String(100), nullable=True)
    billing_state = Column(String(100), nullable=True)
    billing_postal_code = Column(String(20), nullable=True)
    billing_country = Column(String(100), nullable=False, default="India")
    shipping_address = Column(Text, nullable=True)

    currency = Column(String(3), nullable=False, default="INR")
    payment_terms_days = Column(Integer, nullable=False, default=30)
    credit_limit = Column(Numeric(14, 2), nullable=True)
    billing_frequency = Column(String(40), nullable=True)
    place_of_supply = Column(String(100), nullable=True)
    tax_treatment = Column(String(50), nullable=True)

    status = Column(String(30), nullable=False, default="DRAFT")
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)
