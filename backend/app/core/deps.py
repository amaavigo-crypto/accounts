from dataclasses import dataclass, field

from fastapi import Depends, Header, HTTPException, Query, Request
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.models import User
from app.core.security import decode_access_token
from app.database import get_db
from app.shared.models import Company


@dataclass
class Scope:
    tenant_id: int
    company_id: int
    user: User | None
    roles: set[str] = field(default_factory=set)

    @property
    def actor(self) -> str:
        return self.user.email if self.user else "system"

    def has(self, *roles: str) -> bool:
        return "ADMIN" in self.roles or bool(self.roles.intersection(roles))

    def require(self, *roles: str):
        if not self.has(*roles):
            raise HTTPException(status_code=403, detail=f"Requires one of roles: {', '.join(roles)}")


def _user_from_header(db: Session, authorization: str | None) -> User | None:
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    try:
        user_id = decode_access_token(authorization.split(" ", 1)[1])
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    user = db.get(User, user_id)
    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="User inactive or not found")
    return user


def get_current_user(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> User:
    user = _user_from_header(db, authorization)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user


def get_scope(
    request: Request,
    tenant_id: int = Query(...),
    company_id: int = Query(...),
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> Scope:
    """Resolves and authorizes the company the request acts on.

    tenant_id/company_id stay as query params for compatibility with the
    existing frontend, but access is checked against the logged-in user.
    """
    company = db.query(Company).filter(Company.id == company_id, Company.tenant_id == tenant_id).first()
    if not company:
        raise HTTPException(status_code=404, detail="Company not found for this tenant")

    if not authorization and request.method == "GET" and request.query_params.get("access_token"):
        # Lets <a href> / <iframe> open PDFs and files with a token in the URL.
        authorization = "Bearer " + request.query_params["access_token"]
    user = _user_from_header(db, authorization)
    if user is None:
        if settings.AUTH_REQUIRED:
            raise HTTPException(status_code=401, detail="Not authenticated")
        return Scope(tenant_id=tenant_id, company_id=company_id, user=None, roles={"ADMIN"})

    if user.tenant_id != tenant_id:
        raise HTTPException(status_code=403, detail="No access to this tenant")
    roles = {r.role for r in user.roles if r.company_id == company_id}
    if not roles:
        raise HTTPException(status_code=403, detail="No access to this company")
    return Scope(tenant_id=tenant_id, company_id=company_id, user=user, roles=roles)


def legacy_guard(request: Request, scope: Scope = Depends(get_scope)):
    """Router-level guard for pre-existing modules: authenticated, company-scoped,
    auditors are read-only."""
    if request.method not in {"GET", "HEAD", "OPTIONS"} and scope.roles == {"AUDITOR"}:
        raise HTTPException(status_code=403, detail="Auditors have read-only access")
    return scope


def payables_guard(request: Request, scope: Scope = Depends(legacy_guard)):
    """Vendors, vendor bills and payments: everyone in the company can read, only finance roles can change."""
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        scope.require("ACCOUNTS", "FINANCE_REVIEWER", "APPROVER")
    return scope


def require_roles(*roles: str):
    def checker(scope: Scope = Depends(get_scope)) -> Scope:
        scope.require(*roles)
        return scope
    return checker
