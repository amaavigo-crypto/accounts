"""Resolves client / vendor party ledgers (Tally party ledger names)."""
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.deps import Scope


def party_ledger_name(db: Session, scope: Scope, party_type: str, party_id: int) -> str:
    if party_type == "CLIENT":
        from app.modules.client_management.models import Client
        c = db.query(Client).filter(Client.id == party_id, Client.company_id == scope.company_id).first()
        if not c:
            raise HTTPException(status_code=422, detail="Client not found in this company")
        if c.tally_mapping and c.tally_mapping.tally_party_ledger:
            return c.tally_mapping.tally_party_ledger
        return c.legal_name
    if party_type == "VENDOR":
        from app.modules.vendor_management.models import Vendor
        v = db.query(Vendor).filter(Vendor.id == party_id, Vendor.company_id == scope.company_id).first()
        if not v:
            raise HTTPException(status_code=422, detail="Vendor not found in this company")
        return v.tally_ledger_name or v.name
    raise HTTPException(status_code=422, detail="party_type must be CLIENT or VENDOR")
