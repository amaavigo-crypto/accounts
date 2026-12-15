from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.deps import Scope, get_current_user, require_roles
from app.core.models import ROLES, User, UserCompanyRole
from app.core.security import create_access_token, hash_password, verify_password
from app.database import get_db
from app.shared.models import Company

router = APIRouter(prefix="/api/auth", tags=["Auth"])


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class UserCreate(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=150)
    password: str = Field(min_length=10)
    roles: list[str] = Field(min_length=1)


class RoleUpdate(BaseModel):
    roles: list[str]


def _user_payload(user: User, db: Session):
    companies = {}
    for r in user.roles:
        companies.setdefault(r.company_id, []).append(r.role)
    names = {c.id: c.name for c in db.query(Company).filter(Company.id.in_(companies.keys())).all()} if companies else {}
    return {
        "id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "tenant_id": user.tenant_id,
        "companies": [
            {"company_id": cid, "name": names.get(cid), "roles": sorted(roles)}
            for cid, roles in sorted(companies.items())
        ],
    }


@router.post("/login")
def login(data: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == data.email.lower()).first()
    if not user or not user.is_active or not verify_password(data.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    return {"access_token": create_access_token(user.id), "token_type": "bearer", "user": _user_payload(user, db)}


@router.get("/me")
def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _user_payload(user, db)


def _validate_roles(roles: list[str]):
    bad = set(roles) - ROLES
    if bad:
        raise HTTPException(status_code=422, detail=f"Unknown roles: {', '.join(sorted(bad))}")


@router.get("/users")
def list_users(scope: Scope = Depends(require_roles("ADMIN")), db: Session = Depends(get_db)):
    users = db.query(User).join(UserCompanyRole).filter(UserCompanyRole.company_id == scope.company_id).distinct().all()
    return [
        {"id": u.id, "email": u.email, "full_name": u.full_name, "is_active": u.is_active,
         "roles": sorted(r.role for r in u.roles if r.company_id == scope.company_id)}
        for u in users
    ]


@router.post("/users", status_code=201)
def create_user(data: UserCreate, scope: Scope = Depends(require_roles("ADMIN")), db: Session = Depends(get_db)):
    _validate_roles(data.roles)
    email = data.email.lower()
    user = db.query(User).filter(User.email == email).first()
    if user and user.tenant_id != scope.tenant_id:
        raise HTTPException(status_code=409, detail="Email belongs to another tenant")
    if not user:
        user = User(tenant_id=scope.tenant_id, email=email, full_name=data.full_name,
                    password_hash=hash_password(data.password))
        db.add(user)
        db.flush()
    existing = {r.role for r in user.roles if r.company_id == scope.company_id}
    for role in set(data.roles) - existing:
        db.add(UserCompanyRole(user_id=user.id, company_id=scope.company_id, role=role))
    audit(db, scope, "USER_GRANTED", "user", user.id, {"email": email, "roles": data.roles})
    db.commit()
    return {"id": user.id, "email": user.email}


@router.put("/users/{user_id}/roles")
def set_roles(user_id: int, data: RoleUpdate, scope: Scope = Depends(require_roles("ADMIN")), db: Session = Depends(get_db)):
    _validate_roles(data.roles)
    user = db.get(User, user_id)
    if not user or user.tenant_id != scope.tenant_id:
        raise HTTPException(status_code=404, detail="User not found")
    if scope.user and user.id == scope.user.id and "ADMIN" not in data.roles:
        raise HTTPException(status_code=400, detail="You cannot remove your own ADMIN role")
    for r in list(user.roles):
        if r.company_id == scope.company_id:
            db.delete(r)
    db.flush()
    for role in set(data.roles):
        db.add(UserCompanyRole(user_id=user.id, company_id=scope.company_id, role=role))
    audit(db, scope, "USER_ROLES_SET", "user", user.id, {"roles": data.roles})
    db.commit()
    return {"id": user.id, "roles": sorted(set(data.roles))}


@router.post("/users/{user_id}/deactivate")
def deactivate(user_id: int, scope: Scope = Depends(require_roles("ADMIN")), db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if not user or user.tenant_id != scope.tenant_id:
        raise HTTPException(status_code=404, detail="User not found")
    if scope.user and user.id == scope.user.id:
        raise HTTPException(status_code=400, detail="You cannot deactivate yourself")
    user.is_active = False
    audit(db, scope, "USER_DEACTIVATED", "user", user.id)
    db.commit()
    return {"id": user.id, "is_active": False}
