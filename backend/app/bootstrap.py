"""Creates a tenant, company and first ADMIN user.

Usage:
  python -m app.bootstrap --tenant "Amaavigo Group" --company "Amaavigo Digital Solutions LLP" \
      --code AMA --email admin@example.com --name "Admin" --password '...'
  # add a second company to an existing tenant and grant the same admin:
  python -m app.bootstrap --tenant-id 1 --company "Puratech Consultancy Solutions Pvt Ltd" --code PUR --email admin@example.com
"""
import argparse
import getpass

from app import models_registry  # noqa: F401
from app.core.models import User, UserCompanyRole
from app.core.security import hash_password
from app.database import SessionLocal
from app.shared.models import Company, Tenant


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--tenant")
    p.add_argument("--tenant-id", type=int)
    p.add_argument("--company", required=True)
    p.add_argument("--code", required=True)
    p.add_argument("--email", required=True)
    p.add_argument("--name", default="Administrator")
    p.add_argument("--password")
    a = p.parse_args()
    db = SessionLocal()
    try:
        if a.tenant_id:
            tenant = db.get(Tenant, a.tenant_id)
            if not tenant:
                raise SystemExit("Tenant not found")
        else:
            if not a.tenant:
                raise SystemExit("--tenant or --tenant-id required")
            tenant = Tenant(name=a.tenant)
            db.add(tenant)
            db.flush()
        company = Company(tenant_id=tenant.id, name=a.company, legal_name=a.company, code=a.code.upper())
        db.add(company)
        db.flush()
        user = db.query(User).filter(User.email == a.email.lower()).first()
        if not user:
            password = a.password or getpass.getpass("Admin password (min 10 chars): ")
            if len(password) < 10:
                raise SystemExit("Password must be at least 10 characters")
            user = User(tenant_id=tenant.id, email=a.email.lower(), full_name=a.name, password_hash=hash_password(password))
            db.add(user)
            db.flush()
        elif user.tenant_id != tenant.id:
            raise SystemExit("User belongs to another tenant")
        db.add(UserCompanyRole(user_id=user.id, company_id=company.id, role="ADMIN"))
        db.commit()
        print(f"tenant_id={tenant.id} company_id={company.id} admin={user.email}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
