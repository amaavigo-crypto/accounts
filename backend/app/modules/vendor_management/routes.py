
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.modules.vendor_management.models import Vendor
from app.modules.vendor_management.schemas import VendorCreate, VendorUpdate


router = APIRouter(
    prefix="/api/vendors",
    tags=["Vendor Management"]
)


@router.get("/")
def get_vendors(
    tenant_id: int,
    company_id: int,
    db: Session = Depends(get_db)
):
    vendors = db.query(Vendor).filter(
        Vendor.tenant_id == tenant_id,
        Vendor.company_id == company_id
    ).order_by(Vendor.name).all()

    return vendors


@router.post("/")
def create_vendor(
    vendor_data: VendorCreate,
    tenant_id: int,
    company_id: int,
    db: Session = Depends(get_db)
):
    name = vendor_data.name.strip()

    if not name:
        raise HTTPException(status_code=400, detail="Vendor name is required")

    vendor = Vendor(
        tenant_id=tenant_id,
        company_id=company_id,
        name=name,
        email=vendor_data.email,
        phone=vendor_data.phone,
        gstin=vendor_data.gstin,
        pan=vendor_data.pan,
        state_code=vendor_data.state_code,
        tally_ledger_name=vendor_data.tally_ledger_name
    )

    db.add(vendor)
    db.commit()
    db.refresh(vendor)

    return {
        "message": "Vendor created successfully",
        "id": vendor.id
    }


@router.patch("/{vendor_id}")
def update_vendor(
    vendor_id: int,
    vendor_data: VendorUpdate,
    tenant_id: int,
    company_id: int,
    db: Session = Depends(get_db)
):
    vendor = db.query(Vendor).filter(
        Vendor.id == vendor_id,
        Vendor.tenant_id == tenant_id,
        Vendor.company_id == company_id
    ).first()

    if not vendor:
        raise HTTPException(status_code=404, detail="Vendor not found")

    update_data = vendor_data.model_dump(exclude_unset=True)

    if "name" in update_data:
        if update_data["name"] is None or not update_data["name"].strip():
            raise HTTPException(
                status_code=400,
                detail="Vendor name cannot be empty"
            )
        update_data["name"] = update_data["name"].strip()

    for field, value in update_data.items():
        setattr(vendor, field, value)

    db.commit()
    db.refresh(vendor)

    return {"message": "Vendor updated successfully", "id": vendor.id}
