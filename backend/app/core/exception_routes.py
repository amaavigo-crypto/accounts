from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.deps import Scope, get_scope
from app.core.models import AuditEvent, FinanceException
from app.database import get_db

router = APIRouter(prefix="/api/governance", tags=["Governance"])


class ResolveRequest(BaseModel):
    status: str = "RESOLVED"
    note: str


@router.get("/exceptions")
def list_exceptions(status: str = "OPEN", scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    q = db.query(FinanceException).filter(FinanceException.company_id == scope.company_id)
    if status != "ALL":
        q = q.filter(FinanceException.status == status)
    return [
        {"id": e.id, "code": e.code, "severity": e.severity, "owner_role": e.owner_role,
         "message": e.message, "entity_type": e.entity_type, "entity_id": e.entity_id,
         "status": e.status, "resolution_note": e.resolution_note, "resolved_by": e.resolved_by,
         "created_at": e.created_at}
        for e in q.order_by(FinanceException.created_at.desc()).limit(500)
    ]


@router.post("/exceptions/{exception_id}/resolve")
def resolve(exception_id: int, data: ResolveRequest, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    item = db.query(FinanceException).filter(
        FinanceException.id == exception_id, FinanceException.company_id == scope.company_id
    ).first()
    if not item:
        raise HTTPException(status_code=404, detail="Exception not found")
    if item.status != "OPEN":
        raise HTTPException(status_code=409, detail="Exception already closed")
    scope.require(item.owner_role, "FINANCE_REVIEWER", "APPROVER")
    if data.status not in {"RESOLVED", "DISMISSED"}:
        raise HTTPException(status_code=422, detail="Status must be RESOLVED or DISMISSED")
    if not data.note.strip():
        raise HTTPException(status_code=422, detail="Resolution note is required")
    item.status = data.status
    item.resolution_note = data.note.strip()
    item.resolved_by = scope.actor
    item.resolved_at = datetime.utcnow()
    audit(db, scope, "EXCEPTION_" + data.status, "finance_exception", item.id, {"note": data.note})
    db.commit()
    return {"id": item.id, "status": item.status}


@router.get("/self-approved")
def self_approved(month: str, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    """Entries approved by the person who made them (solo approval), for the CA's monthly review. month = YYYY-MM"""
    scope.require("AUDITOR", "FINANCE_REVIEWER", "APPROVER", "CA")
    try:
        start = datetime.strptime(month, "%Y-%m")
    except ValueError:
        raise HTTPException(status_code=422, detail="Month must look like 2026-12")
    end = datetime(start.year + (start.month == 12), start.month % 12 + 1, 1)
    rows = db.query(AuditEvent).filter(AuditEvent.company_id == scope.company_id, AuditEvent.action == "SELF_APPROVED",
                                       AuditEvent.created_at >= start, AuditEvent.created_at < end).order_by(AuditEvent.id)
    return [{"id": a.id, "actor": a.actor, "details": a.details, "created_at": a.created_at} for a in rows]


@router.get("/audit")
def audit_log(entity_type: str | None = None, entity_id: str | None = None, limit: int = 200,
              scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    scope.require("AUDITOR", "FINANCE_REVIEWER", "APPROVER", "CA")
    q = db.query(AuditEvent).filter(AuditEvent.company_id == scope.company_id)
    if entity_type:
        q = q.filter(AuditEvent.entity_type == entity_type)
    if entity_id:
        q = q.filter(AuditEvent.entity_id == entity_id)
    return [
        {"id": a.id, "actor": a.actor, "action": a.action, "entity_type": a.entity_type,
         "entity_id": a.entity_id, "details": a.details, "created_at": a.created_at}
        for a in q.order_by(AuditEvent.id.desc()).limit(min(limit, 1000))
    ]
