from sqlalchemy import Boolean, Column, Date, ForeignKey, Integer, String, Text

from app.database import Base


class Tenant(Base):
    __tablename__ = "tenants"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(150), nullable=False)


class Company(Base):
    __tablename__ = "companies"

    id = Column(Integer, primary_key=True, index=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    name = Column(String(150), nullable=False)
    gstin = Column(String(20), nullable=True)

    # FIN-001 / ACC-001 legal and tax configuration
    code = Column(String(10))                     # e.g. AMA, PUR — used in numbering
    legal_name = Column(String(200))
    entity_type = Column(String(20))              # LLP / PVT_LTD / OTHER
    pan = Column(String(10))
    tan = Column(String(10))
    cin_llpin = Column(String(30))
    state_code = Column(String(2))                # GST state code, e.g. 27 = Maharashtra
    registered_address = Column(Text)
    city = Column(String(100))
    pincode = Column(String(6))
    base_currency = Column(String(3), nullable=False, default="INR")
    einvoice_applicable = Column(Boolean, nullable=False, default=False)
    lut_number = Column(String(60))
    lut_valid_from = Column(Date)
    lut_valid_to = Column(Date)
    tally_company_name = Column(String(200))      # exact company name loaded in TallyPrime
    is_active = Column(Boolean, nullable=False, default=True)
    # One-person finance teams: the only approver may approve their own entries. Every use is audited.
    solo_approval = Column(Boolean, nullable=False, default=False, server_default="false")
