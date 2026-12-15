
from sqlalchemy import Column, Integer, String, ForeignKey

from app.database import Base


class Vendor(Base):
    __tablename__ = "vendors"

    id = Column(Integer, primary_key=True, index=True)
    tenant_id = Column(Integer, ForeignKey("tenants.id"), nullable=False)
    company_id = Column(Integer, ForeignKey("companies.id"), nullable=False)

    name = Column(String(150), nullable=False)
    email = Column(String(150))
    phone = Column(String(20))
    gstin = Column(String(20))
    pan = Column(String(10))
    state_code = Column(String(2))
    tally_ledger_name = Column(String(200))
