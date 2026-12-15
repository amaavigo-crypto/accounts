
from datetime import date, timedelta
from decimal import Decimal

from app.database import SessionLocal
from app.shared.models import Tenant, Company
from app.modules.vendor_management.models import Vendor
from app.modules.accounts_payable.models import VendorBill
from app import models_registry  # noqa: F401

db = SessionLocal()

try:
    tenant = Tenant(name="Demo Client")
    db.add(tenant)
    db.flush()

    company = Company(
        tenant_id=tenant.id,
        name="Amaavigo Technologies",
        gstin="27ABCDE1234F1Z5"
    )
    db.add(company)
    db.flush()

    vendors = [
        Vendor(
            tenant_id=tenant.id,
            company_id=company.id,
            name="ABC Technologies",
            email="abc@example.com"
        ),
        Vendor(
            tenant_id=tenant.id,
            company_id=company.id,
            name="Office Supplies India",
            email="supplies@example.com"
        ),
        Vendor(
            tenant_id=tenant.id,
            company_id=company.id,
            name="Cloud Services Pvt Ltd",
            email="cloud@example.com"
        )
    ]

    db.add_all(vendors)
    db.flush()

    today = date.today()

    bills = [
        VendorBill(
            tenant_id=tenant.id,
            company_id=company.id,
            vendor_id=vendors[0].id,
            bill_number="ABC-001",
            bill_date=today - timedelta(days=20),
            due_date=today - timedelta(days=5),
            subtotal=Decimal("25000"),
            tax_amount=Decimal("4500"),
            total_amount=Decimal("29500"),
            status="APPROVED"
        ),
        VendorBill(
            tenant_id=tenant.id,
            company_id=company.id,
            vendor_id=vendors[1].id,
            bill_number="OFF-002",
            bill_date=today - timedelta(days=5),
            due_date=today + timedelta(days=5),
            subtotal=Decimal("10000"),
            tax_amount=Decimal("1800"),
            total_amount=Decimal("11800"),
            status="APPROVED"
        ),
        VendorBill(
            tenant_id=tenant.id,
            company_id=company.id,
            vendor_id=vendors[2].id,
            bill_number="CLD-003",
            bill_date=today,
            due_date=today + timedelta(days=30),
            subtotal=Decimal("15000"),
            tax_amount=Decimal("2700"),
            total_amount=Decimal("17700"),
            status="APPROVED"
        )
    ]

    db.add_all(bills)
    db.commit()

    print("Demo data created!")
    print(f"Tenant ID: {tenant.id}")
    print(f"Company ID: {company.id}")

except Exception:
    db.rollback()
    raise
finally:
    db.close()
