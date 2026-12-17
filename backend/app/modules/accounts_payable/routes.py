
from datetime import date, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.deps import Scope, get_scope
from app.database import get_db
from app.modules.accounts_payable.models import VendorBill, VendorPayment
from app.modules.vendor_management.models import Vendor
from app.modules.accounts_payable.schemas import (
    BillCreate,
    BillUpdate,
    PaymentCreate
)

router = APIRouter(
    prefix="/api/payables",
    tags=["Accounts Payable"]
)


# -----------------------------------------
# COMMON HELPER
# -----------------------------------------

def get_bill_balance(db: Session, bill: VendorBill):
    paid = sum(
        (payment.amount for payment in bill.payments),
        Decimal("0")
    )
    return bill.total_amount - (bill.tds_amount or Decimal("0")) - paid


# -----------------------------------------
# DASHBOARD
# -----------------------------------------

@router.get("/dashboard")
def dashboard(
    tenant_id: int,
    company_id: int,
    db: Session = Depends(get_db)
):
    bills = db.query(VendorBill).filter(
        VendorBill.tenant_id == tenant_id,
        VendorBill.company_id == company_id,
        VendorBill.status != "CANCELLED"
    ).all()

    today = date.today()

    outstanding = Decimal("0")
    overdue = Decimal("0")
    due_soon = Decimal("0")
    paid_this_month = Decimal("0")

    for bill in bills:
        balance = get_bill_balance(db, bill)

        if balance > 0:
            outstanding += balance

            if bill.due_date < today:
                overdue += balance
            elif bill.due_date <= today + timedelta(days=7):
                due_soon += balance

        for payment in bill.payments:
            if (
                payment.payment_date.year == today.year
                and payment.payment_date.month == today.month
            ):
                paid_this_month += payment.amount

    return {
        "total_outstanding": outstanding,
        "overdue_amount": overdue,
        "due_soon": due_soon,
        "paid_this_month": paid_this_month
    }


# -----------------------------------------
# LIST VENDOR BILLS
# -----------------------------------------

@router.get("/bills")
def list_bills(
    tenant_id: int,
    company_id: int,
    db: Session = Depends(get_db)
):
    bills = db.query(VendorBill).filter(
        VendorBill.tenant_id == tenant_id,
        VendorBill.company_id == company_id
    ).order_by(VendorBill.due_date).all()

    result = []
    today = date.today()

    for bill in bills:
        balance = get_bill_balance(db, bill)

        # Payment status
        if bill.status == "CANCELLED":
            payment_status = "CANCELLED"
        elif balance == 0:
            payment_status = "PAID"
        elif bill.due_date < today:
            payment_status = "OVERDUE"
        elif balance < bill.total_amount - (bill.tds_amount or Decimal("0")):
            payment_status = "PARTIALLY PAID"
        else:
            payment_status = "UNPAID"

        # Due-date status
        if bill.status == "CANCELLED":
            due_status = "CANCELLED"
        elif balance == 0:
            due_status = "PAID"
        elif bill.due_date < today:
            due_status = "OVERDUE"
        elif bill.due_date == today:
            due_status = "DUE TODAY"
        elif bill.due_date <= today + timedelta(days=7):
            due_status = "DUE SOON"
        else:
            due_status = "UPCOMING"

        result.append({
            "id": bill.id,
            "vendor": bill.vendor.name,
            "vendor_id": bill.vendor_id,
            "bill_number": bill.bill_number,
            "bill_date": bill.bill_date,
            "due_date": bill.due_date,
            "total_amount": bill.total_amount,
            "paid_amount": bill.total_amount - (bill.tds_amount or Decimal("0")) - balance,
            "subtotal": bill.subtotal,
            "tax_amount": bill.tax_amount,
            "tds_amount": bill.tds_amount,
            "journal_id": bill.journal_id,
            "outstanding": balance,
            "payment_status": payment_status,
            "due_status": due_status
        })

    return result


# -----------------------------------------
# BILL DETAILS
# -----------------------------------------

@router.get("/bills/{bill_id}")
def get_bill_details(
    bill_id: int,
    tenant_id: int,
    company_id: int,
    db: Session = Depends(get_db)
):
    bill = db.query(VendorBill).filter(
        VendorBill.id == bill_id,
        VendorBill.tenant_id == tenant_id,
        VendorBill.company_id == company_id
    ).first()

    if not bill:
        raise HTTPException(
            status_code=404,
            detail="Vendor bill not found"
        )

    balance = get_bill_balance(db, bill)

    payments = sorted(
        bill.payments,
        key=lambda payment: payment.payment_date,
        reverse=True
    )

    return {
        "id": bill.id,
        "vendor": bill.vendor.name,
        "vendor_id": bill.vendor_id,
        "bill_number": bill.bill_number,
        "bill_date": bill.bill_date,
        "due_date": bill.due_date,
        "description": bill.description,
        "subtotal": bill.subtotal,
        "tax_amount": bill.tax_amount,
        "total_amount": bill.total_amount,
        "paid_amount": bill.total_amount - (bill.tds_amount or Decimal("0")) - balance,
        "tds_amount": bill.tds_amount,
        "journal_id": bill.journal_id,
        "outstanding": balance,
        "status": bill.status,
        "payments": [
            {
                "id": payment.id,
                "amount": payment.amount,
                "payment_date": payment.payment_date,
                "payment_method": payment.payment_method,
                "reference": payment.reference,
                "notes": payment.notes,
                "journal_id": payment.journal_id
            }
            for payment in payments
        ]
    }


# -----------------------------------------
# CREATE VENDOR BILL
# -----------------------------------------

@router.post("/bills")
def create_bill(
    data: BillCreate,
    tenant_id: int,
    company_id: int,
    db: Session = Depends(get_db)
):
    vendor = db.query(Vendor).filter(
        Vendor.id == data.vendor_id,
        Vendor.tenant_id == tenant_id,
        Vendor.company_id == company_id
    ).first()

    if not vendor:
        raise HTTPException(
            status_code=404,
            detail="Vendor not found"
        )

    if data.due_date < data.bill_date:
        raise HTTPException(
            status_code=400,
            detail="Due date cannot be before bill date"
        )

    existing = db.query(VendorBill).filter(
        VendorBill.tenant_id == tenant_id,
        VendorBill.company_id == company_id,
        VendorBill.vendor_id == data.vendor_id,
        VendorBill.bill_number == data.bill_number
    ).first()

    if existing:
        raise HTTPException(
            status_code=409,
            detail="This vendor bill already exists"
        )

    bill = VendorBill(
        tenant_id=tenant_id,
        company_id=company_id,
        vendor_id=data.vendor_id,
        bill_number=data.bill_number,
        bill_date=data.bill_date,
        due_date=data.due_date,
        description=data.description,
        subtotal=data.subtotal,
        tax_amount=data.tax_amount,
        total_amount=data.subtotal + data.tax_amount,
        status="APPROVED"
    )

    db.add(bill)
    db.commit()
    db.refresh(bill)

    return {
        "message": "Vendor bill created",
        "bill_id": bill.id
    }


# -----------------------------------------
# EDIT VENDOR BILL
# -----------------------------------------

@router.patch("/bills/{bill_id}")
def update_bill(
    bill_id: int,
    bill_data: BillUpdate,
    tenant_id: int,
    company_id: int,
    db: Session = Depends(get_db)
):
    bill = db.query(VendorBill).filter(
        VendorBill.id == bill_id,
        VendorBill.tenant_id == tenant_id,
        VendorBill.company_id == company_id
    ).first()

    if not bill:
        raise HTTPException(
            status_code=404,
            detail="Bill not found"
        )

    if bill.journal_id:
        raise HTTPException(
            status_code=409,
            detail="Bill is posted to the books; correct it with a debit note or journal"
        )

    if bill.status == "CANCELLED":
        raise HTTPException(
            status_code=400,
            detail="Cancelled bills cannot be edited"
        )

    update_data = bill_data.model_dump(exclude_unset=True)

    # Prevent null values for required fields
    required_fields = [
        "vendor_id",
        "bill_number",
        "bill_date",
        "due_date",
        "subtotal",
        "tax_amount"
    ]

    for field in required_fields:
        if field in update_data and update_data[field] is None:
            raise HTTPException(
                status_code=400,
                detail=f"{field} cannot be empty"
            )

    # Validate vendor
    if "vendor_id" in update_data:
        vendor = db.query(Vendor).filter(
            Vendor.id == update_data["vendor_id"],
            Vendor.tenant_id == tenant_id,
            Vendor.company_id == company_id
        ).first()

        if not vendor:
            raise HTTPException(
                status_code=400,
                detail="Invalid vendor"
            )

    new_vendor_id = update_data.get(
        "vendor_id",
        bill.vendor_id
    )

    new_bill_number = update_data.get(
        "bill_number",
        bill.bill_number
    )

    # Check duplicate bill number
    duplicate = db.query(VendorBill).filter(
        VendorBill.tenant_id == tenant_id,
        VendorBill.company_id == company_id,
        VendorBill.vendor_id == new_vendor_id,
        VendorBill.bill_number == new_bill_number,
        VendorBill.id != bill_id
    ).first()

    if duplicate:
        raise HTTPException(
            status_code=400,
            detail="Bill number already exists for this vendor"
        )

    bill_date = update_data.get(
        "bill_date",
        bill.bill_date
    )

    due_date = update_data.get(
        "due_date",
        bill.due_date
    )

    if due_date < bill_date:
        raise HTTPException(
            status_code=400,
            detail="Due date cannot be before bill date"
        )

    subtotal = Decimal(str(
        update_data.get("subtotal", bill.subtotal)
    ))

    tax_amount = Decimal(str(
        update_data.get("tax_amount", bill.tax_amount or Decimal("0"))
    ))

    new_total = subtotal + tax_amount

    # Calculate amount already paid
    paid_amount = db.query(
        func.coalesce(
            func.sum(VendorPayment.amount),
            0
        )
    ).filter(
        VendorPayment.tenant_id == tenant_id,
        VendorPayment.company_id == company_id,
        VendorPayment.bill_id == bill_id
    ).scalar()

    if new_total < Decimal(str(paid_amount)):
        raise HTTPException(
            status_code=400,
            detail="Bill total cannot be less than amount already paid"
        )

    # Apply updates
    for field, value in update_data.items():
        setattr(bill, field, value)

    bill.total_amount = new_total

    db.commit()
    db.refresh(bill)

    return {
        "message": "Bill updated successfully",
        "id": bill.id,
        "bill_number": bill.bill_number,
        "total_amount": bill.total_amount
    }


# -----------------------------------------
# CANCEL VENDOR BILL
# -----------------------------------------

@router.patch("/bills/{bill_id}/cancel")
def cancel_bill(
    bill_id: int,
    tenant_id: int,
    company_id: int,
    db: Session = Depends(get_db)
):
    bill = db.query(VendorBill).filter(
        VendorBill.id == bill_id,
        VendorBill.tenant_id == tenant_id,
        VendorBill.company_id == company_id
    ).first()

    if not bill:
        raise HTTPException(
            status_code=404,
            detail="Bill not found"
        )

    if bill.journal_id:
        raise HTTPException(
            status_code=409,
            detail="Bill is posted to the books; correct it with a debit note or journal"
        )

    if bill.status == "CANCELLED":
        raise HTTPException(
            status_code=400,
            detail="Bill is already cancelled"
        )

    payment_count = db.query(VendorPayment).filter(
        VendorPayment.tenant_id == tenant_id,
        VendorPayment.company_id == company_id,
        VendorPayment.bill_id == bill_id
    ).count()

    if payment_count > 0:
        raise HTTPException(
            status_code=400,
            detail="Bills with recorded payments cannot be cancelled"
        )

    bill.status = "CANCELLED"

    db.commit()
    db.refresh(bill)

    return {
        "message": "Bill cancelled successfully",
        "id": bill.id
    }


# -----------------------------------------
# PAYMENTS
# -----------------------------------------

@router.post("/bills/{bill_id}/payments")
def record_payment(
    bill_id: int,
    data: PaymentCreate,
    tenant_id: int,
    company_id: int,
    scope: Scope = Depends(get_scope),
    db: Session = Depends(get_db)
):
    bill = db.query(VendorBill).filter(
        VendorBill.id == bill_id,
        VendorBill.tenant_id == tenant_id,
        VendorBill.company_id == company_id
    ).first()

    if not bill:
        raise HTTPException(
            status_code=404,
            detail="Vendor bill not found"
        )

    if bill.status == "CANCELLED":
        raise HTTPException(
            status_code=400,
            detail="Cannot record payment for a cancelled bill"
        )

    balance = get_bill_balance(db, bill)

    if data.amount <= 0:
        raise HTTPException(
            status_code=400,
            detail="Payment amount must be greater than zero"
        )

    if data.amount > balance:
        raise HTTPException(
            status_code=400,
            detail="Payment exceeds outstanding balance"
        )

    payment = VendorPayment(
        tenant_id=tenant_id,
        company_id=company_id,
        bill_id=bill.id,
        amount=data.amount,
        payment_date=data.payment_date,
        payment_method=data.payment_method,
        reference=data.reference,
        notes=data.notes
    )

    db.add(payment)
    db.flush()

    # A payment row alone does not touch the ledger. Send it for posting if we can, otherwise put it on the exceptions list.
    posted_request_id, next_step = None, None
    if data.bank_account_id and bill.journal_id:
        from app.core.audit import audit
        from app.modules.foundation.models import Account
        from app.modules.payables_posting.models import BillPostingRequest
        bank = db.query(Account).filter(Account.id == data.bank_account_id, Account.company_id == company_id).first()
        if not bank or not bank.is_bank:
            db.rollback()
            raise HTTPException(status_code=422, detail="Not a bank account of this company")
        actor = scope.actor
        req = BillPostingRequest(tenant_id=tenant_id, company_id=company_id, kind="PAYMENT", vendor_payment_id=payment.id,
                                 vendor_bill_id=bill.id, bank_account_id=bank.id, notes=data.notes, created_by=actor)
        db.add(req)
        db.flush()
        posted_request_id = req.id
        audit(db, scope, "PAYMENT_POSTING_REQUESTED", "vendor_bill", bill.id, {"payment_id": payment.id, "amount": data.amount})
    else:
        from app.core.audit import raise_exception
        next_step = ("Post the vendor bill first, then send this payment for approval." if not bill.journal_id
                     else "Send this payment for posting: choose the bank account on the bill page.")
        raise_exception(db, tenant_id, company_id, "VENDOR_PAYMENT_NOT_POSTED",
                        f"Payment {payment.amount} on bill {bill.bill_number} is recorded but not in the books. {next_step}",
                        severity="MEDIUM", owner_role="ACCOUNTS", entity_type="vendor_payment", entity_id=payment.id)
    db.commit()
    db.refresh(payment)

    return {
        "message": "Payment recorded",
        "payment_id": payment.id,
        "outstanding": balance - data.amount,
        "posting_request_id": posted_request_id,
        "posted_to_books": False,
        "next_step": next_step or "Waiting for a second person to approve the posting",
    }


