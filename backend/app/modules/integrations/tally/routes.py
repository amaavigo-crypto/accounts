from datetime import datetime
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.deps import Scope, get_scope, require_roles
from app.core.security import hash_api_token, new_api_token
from app.database import get_db
from app.modules.integrations.tally import services
from app.modules.integrations.tally.models import TallyConnector, TallyOutbox
from app.modules.ledger.models import JournalEntry

router = APIRouter(prefix="/api/integrations/tally", tags=["Tally Integration"])


# ---------------- Admin side ----------------

class ConnectorCreate(BaseModel):
    name: str = Field(min_length=2, max_length=100)


@router.post("/connectors", status_code=201)
def create_connector(data: ConnectorCreate, scope: Scope = Depends(require_roles("ADMIN")), db: Session = Depends(get_db)):
    token = new_api_token()
    c = TallyConnector(tenant_id=scope.tenant_id, name=data.name, token_hash=hash_api_token(token), created_by=scope.actor)
    db.add(c)
    db.flush()
    audit(db, scope, "TALLY_CONNECTOR_CREATED", "tally_connector", c.id, {"name": data.name})
    db.commit()
    return {"id": c.id, "name": c.name, "token": token, "note": "Store this token in the connector's config. It is shown only once."}


@router.get("/connectors")
def list_connectors(scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    rows = db.query(TallyConnector).filter(TallyConnector.tenant_id == scope.tenant_id)
    return [{"id": c.id, "name": c.name, "is_active": c.is_active, "last_seen_at": c.last_seen_at,
             "tally_version": c.tally_version} for c in rows]


@router.post("/connectors/{connector_id}/revoke")
def revoke_connector(connector_id: int, scope: Scope = Depends(require_roles("ADMIN")), db: Session = Depends(get_db)):
    c = db.query(TallyConnector).filter(TallyConnector.id == connector_id, TallyConnector.tenant_id == scope.tenant_id).first()
    if not c:
        raise HTTPException(status_code=404, detail="Connector not found")
    c.is_active = False
    audit(db, scope, "TALLY_CONNECTOR_REVOKED", "tally_connector", c.id)
    db.commit()
    return {"id": c.id, "is_active": False}


def _out(i: TallyOutbox):
    return {"id": i.id, "journal_id": i.journal_id, "external_reference": i.external_reference,
            "voucher_type": i.voucher_type, "status": i.status, "attempts": i.attempts,
            "last_error": i.last_error, "tally_voucher_number": i.tally_voucher_number,
            "tally_master_id": i.tally_master_id, "verified_at": i.verified_at,
            "created_at": i.created_at, "updated_at": i.updated_at}


@router.get("/outbox")
def outbox(status: Optional[str] = None, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    services.sweep_stale_claims(db)
    db.commit()
    q = db.query(TallyOutbox).filter(TallyOutbox.company_id == scope.company_id)
    if status:
        q = q.filter(TallyOutbox.status == status)
    return [_out(i) for i in q.order_by(TallyOutbox.id.desc()).limit(500)]


@router.get("/outbox/{item_id}")
def outbox_item(item_id: int, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    i = db.query(TallyOutbox).filter(TallyOutbox.id == item_id, TallyOutbox.company_id == scope.company_id).first()
    if not i:
        raise HTTPException(status_code=404, detail="Not found")
    return {**_out(i), "payload": i.payload, "request_xml": i.request_xml, "last_response": i.last_response}


@router.post("/outbox/{item_id}/retry")
def retry(item_id: int, scope: Scope = Depends(require_roles("FINANCE_REVIEWER", "ACCOUNTS")), db: Session = Depends(get_db)):
    i = db.query(TallyOutbox).filter(TallyOutbox.id == item_id, TallyOutbox.company_id == scope.company_id).with_for_update().first()
    if not i:
        raise HTTPException(status_code=404, detail="Not found")
    services.retry(db, scope, i)
    db.commit()
    return _out(i)


@router.post("/journals/{journal_id}/queue")
def queue_journal(journal_id: int, scope: Scope = Depends(require_roles("FINANCE_REVIEWER", "ACCOUNTS")), db: Session = Depends(get_db)):
    """Queue an approved journal whose sync was blocked by missing mappings."""
    e = db.query(JournalEntry).filter(JournalEntry.id == journal_id, JournalEntry.company_id == scope.company_id).with_for_update().first()
    if not e or e.status != "APPROVED":
        raise HTTPException(status_code=404, detail="Approved journal not found")
    item = services.requeue_for_entry(db, scope, e)
    db.commit()
    if not item:
        raise HTTPException(status_code=422, detail="Still missing Tally mappings; see exceptions")
    return _out(item)


# ---------------- Connector side (token auth) ----------------

def connector_auth(x_connector_token: str = Header(...), db: Session = Depends(get_db)) -> TallyConnector:
    c = db.query(TallyConnector).filter(TallyConnector.token_hash == hash_api_token(x_connector_token),
                                        TallyConnector.is_active.is_(True)).first()
    if not c:
        raise HTTPException(status_code=401, detail="Invalid connector token")
    return c


class ClaimRequest(BaseModel):
    max_jobs: int = Field(default=10, ge=1, le=50)
    tally_version: Optional[str] = None


@router.post("/connector/claim")
def claim(data: ClaimRequest, connector: TallyConnector = Depends(connector_auth), db: Session = Depends(get_db)):
    services.sweep_stale_claims(db)
    connector.last_seen_at = datetime.utcnow()
    if data.tally_version:
        connector.tally_version = data.tally_version
    items = db.query(TallyOutbox).filter(
        TallyOutbox.tenant_id == connector.tenant_id,
        or_(TallyOutbox.status == "QUEUED", TallyOutbox.status == "UNCERTAIN"),
    ).order_by(TallyOutbox.id).with_for_update(skip_locked=True).limit(data.max_jobs).all()
    jobs = []
    for i in items:
        mode = "RECONCILE_THEN_POST" if i.status == "UNCERTAIN" or i.attempts > 0 else "POST"
        i.attempts += 1
        i.claimed_by = connector.id
        i.claimed_at = datetime.utcnow()
        services._set_status(db, i, "SENT")
        jobs.append({"job_id": i.id, "mode": mode, "tally_company_name": i.tally_company_name,
                     "external_reference": i.external_reference, "voucher_type": i.voucher_type,
                     "request_xml": i.request_xml, "payload": i.payload})
    db.commit()
    return {"jobs": jobs}


class ReadbackLine(BaseModel):
    ledger: str
    type: Literal["DEBIT", "CREDIT"]
    amount: str


class Readback(BaseModel):
    date: Optional[str] = None
    total_debit: str
    ledger_entries: Optional[list[ReadbackLine]] = None


class ReportRequest(BaseModel):
    job_id: int
    outcome: Literal["CREATED", "ALREADY_EXISTS", "REJECTED", "UNKNOWN", "OFFLINE"]
    tally_voucher_number: Optional[str] = None
    tally_master_id: Optional[str] = None
    tally_guid: Optional[str] = None
    error: Optional[str] = None
    raw_response: Optional[str] = None
    readback: Optional[Readback] = None


@router.post("/connector/report")
def report(data: ReportRequest, connector: TallyConnector = Depends(connector_auth), db: Session = Depends(get_db)):
    item = db.query(TallyOutbox).filter(TallyOutbox.id == data.job_id, TallyOutbox.tenant_id == connector.tenant_id).with_for_update().first()
    if not item:
        raise HTTPException(status_code=404, detail="Job not found")
    connector.last_seen_at = datetime.utcnow()
    payload = data.model_dump()
    if data.readback:
        payload["readback"] = data.readback.model_dump()
    services.apply_report(db, item, data.outcome, payload)
    db.commit()
    return {"job_id": item.id, "status": item.status}
