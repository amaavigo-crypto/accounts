from sqlalchemy.orm import Session

from app.core.models import AuditEvent, FinanceException


def _jsonable(value):
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def audit(db: Session, scope, action: str, entity_type: str, entity_id=None, details: dict | None = None):
    db.add(AuditEvent(
        tenant_id=scope.tenant_id,
        company_id=scope.company_id,
        user_id=scope.user.id if scope.user else None,
        actor=scope.actor,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        details=_jsonable(details or {}),
    ))


def raise_exception(db: Session, tenant_id: int, company_id: int, code: str, message: str,
                    severity: str = "MEDIUM", owner_role: str = "ACCOUNTS",
                    entity_type: str | None = None, entity_id=None) -> FinanceException:
    existing = db.query(FinanceException).filter(
        FinanceException.company_id == company_id,
        FinanceException.code == code,
        FinanceException.entity_type == entity_type,
        FinanceException.entity_id == (str(entity_id) if entity_id is not None else None),
        FinanceException.status == "OPEN",
    ).first()
    if existing:
        return existing
    item = FinanceException(
        tenant_id=tenant_id, company_id=company_id, code=code, message=message,
        severity=severity, owner_role=owner_role, entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
    )
    db.add(item)
    return item
