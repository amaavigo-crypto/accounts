from datetime import date, datetime
from decimal import Decimal
import os
import smtplib
from email.message import EmailMessage

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session, joinedload

from app.core.deps import Scope, get_scope
from app.database import get_db
from app.modules.client_management.models import Client
from app.modules.accounts_receivable.models import ARInvoice, ARReminderLog
from app.modules.accounts_receivable.schemas import ARInvoiceCreate
from app.modules.accounts_receivable.reminder_service import generate_reminder_drafts

router = APIRouter(
    prefix="/api/receivables",
    tags=["Accounts Receivable"]
)


def _invoice_query(db: Session, tenant_id: int, company_id: int):
    return db.query(ARInvoice).options(
        joinedload(ARInvoice.client)
    ).filter(
        ARInvoice.tenant_id == tenant_id,
        ARInvoice.company_id == company_id
    )


def _serialize_invoice(invoice: ARInvoice):
    today = date.today()
    balance = Decimal(str(invoice.outstanding_amount or 0))

    if invoice.status == "CANCELLED":
        status = "CANCELLED"
    elif balance <= 0:
        status = "PAID"
    elif invoice.due_date < today:
        status = "OVERDUE"
    elif invoice.amount_received > 0:
        status = "PARTIALLY_PAID"
    else:
        status = "OPEN"

    return {
        "id": invoice.id,
        "client_id": invoice.client_id,
        "client_name": invoice.client_name,
        "source_system": invoice.source_system,
        "source_reference": invoice.source_reference,
        "invoice_number": invoice.invoice_number,
        "invoice_date": invoice.invoice_date,
        "due_date": invoice.due_date,
        "currency": invoice.currency,
        "invoice_amount": invoice.invoice_amount,
        "amount_received": invoice.amount_received,
        "outstanding_amount": invoice.outstanding_amount,
        "status": status,
        "days_overdue": max((today - invoice.due_date).days, 0) if balance > 0 else 0,
        "notes": invoice.notes,
        "created_at": invoice.created_at,
    }


@router.post("/invoices", status_code=201)
def create_ar_invoice(
    data: ARInvoiceCreate,
    tenant_id: int,
    company_id: int,
    db: Session = Depends(get_db)
):
    if data.due_date < data.invoice_date:
        raise HTTPException(status_code=400, detail="Due date cannot be before invoice date")

    client = db.query(Client).filter(
        Client.id == data.client_id,
        Client.tenant_id == tenant_id,
        Client.company_id == company_id
    ).first()
    if not client:
        raise HTTPException(status_code=404, detail="Client not found in this company")

    invoice_number = data.invoice_number.strip()
    if not invoice_number:
        raise HTTPException(status_code=400, detail="Invoice number is required")

    existing = db.query(ARInvoice).filter(
        ARInvoice.tenant_id == tenant_id,
        ARInvoice.company_id == company_id,
        ARInvoice.client_id == data.client_id,
        ARInvoice.invoice_number == invoice_number
    ).first()
    if existing:
        raise HTTPException(status_code=409, detail="This invoice is already registered in Accounts Receivable")

    if data.source_reference:
        source_duplicate = db.query(ARInvoice).filter(
            ARInvoice.tenant_id == tenant_id,
            ARInvoice.company_id == company_id,
            ARInvoice.source_system == data.source_system,
            ARInvoice.source_reference == data.source_reference.strip()
        ).first()
        if source_duplicate:
            raise HTTPException(status_code=409, detail="This source invoice has already been imported")

    amount = Decimal(data.invoice_amount).quantize(Decimal("0.01"))
    invoice = ARInvoice(
        tenant_id=tenant_id,
        company_id=company_id,
        client_id=client.id,
        source_system=data.source_system,
        source_reference=data.source_reference.strip() if data.source_reference else None,
        invoice_number=invoice_number,
        invoice_date=data.invoice_date,
        due_date=data.due_date,
        currency=data.currency.upper(),
        client_name=client.legal_name,
        invoice_amount=amount,
        amount_received=Decimal("0.00"),
        outstanding_amount=amount,
        status="OPEN",
        notes=data.notes
    )

    db.add(invoice)
    db.commit()
    db.refresh(invoice)

    return {
        "message": "Invoice registered in Accounts Receivable",
        "invoice_id": invoice.id,
        "invoice_number": invoice.invoice_number,
        "outstanding_amount": str(invoice.outstanding_amount)
    }


@router.get("/invoices")
def list_ar_invoices(
    tenant_id: int,
    company_id: int,
    status: str = "",
    search: str = "",
    db: Session = Depends(get_db)
):
    query = _invoice_query(db, tenant_id, company_id)
    if search.strip():
        term = f"%{search.strip()}%"
        query = query.filter(
            (ARInvoice.invoice_number.ilike(term)) |
            (ARInvoice.client_name.ilike(term))
        )
    invoices = query.order_by(ARInvoice.due_date.asc(), ARInvoice.id.desc()).all()
    result = [_serialize_invoice(invoice) for invoice in invoices]

    if status.strip():
        wanted = status.strip().upper()
        result = [item for item in result if item["status"] == wanted]

    return result


@router.get("/invoices/{invoice_id}")
def get_ar_invoice(
    invoice_id: int,
    tenant_id: int,
    company_id: int,
    db: Session = Depends(get_db)
):
    invoice = _invoice_query(db, tenant_id, company_id).filter(
        ARInvoice.id == invoice_id
    ).first()
    if not invoice:
        raise HTTPException(status_code=404, detail="Receivable invoice not found")
    return _serialize_invoice(invoice)


def _serialize_reminder(reminder: ARReminderLog):
    return {
        "id": reminder.id,
        "invoice_id": reminder.invoice_id,
        "reminder_stage": reminder.reminder_stage,
        "scheduled_for": reminder.scheduled_for,
        "recipient_email": reminder.recipient_email,
        "subject": reminder.subject,
        "message": reminder.message,
        "status": reminder.status,
        "created_at": reminder.created_at,
    }


@router.post("/reminders/generate")
def generate_ar_reminder_drafts(
    tenant_id: int,
    company_id: int,
    run_date: date = None,
    db: Session = Depends(get_db)
):
    """
    Generate due collection reminder drafts up to run_date.
    Safe to run repeatedly: one draft per invoice and reminder stage.
    No email is sent by this endpoint.
    """
    target_date = run_date or date.today()
    created = generate_reminder_drafts(db, tenant_id, company_id, target_date)

    return {
        "message": "Reminder drafts generated. No emails were sent.",
        "run_date": target_date,
        "created_count": len(created),
        "reminders": [_serialize_reminder(item) for item in created]
    }

@router.get("/reminders")
def list_ar_reminder_drafts(
    tenant_id: int,
    company_id: int,
    status: str = "",
    db: Session = Depends(get_db)
):
    query = db.query(ARReminderLog).filter(
        ARReminderLog.tenant_id == tenant_id,
        ARReminderLog.company_id == company_id
    )
    if status.strip():
        query = query.filter(ARReminderLog.status == status.strip().upper())

    reminders = query.order_by(
        ARReminderLog.scheduled_for.desc(),
        ARReminderLog.id.desc()
    ).all()
    return [_serialize_reminder(item) for item in reminders]


@router.put("/reminders/{reminder_id}")
def edit_ar_reminder(
    reminder_id: int,
    tenant_id: int,
    company_id: int,
    data: dict,
    db: Session = Depends(get_db),
):
    reminder = db.query(ARReminderLog).filter(
        ARReminderLog.id == reminder_id,
        ARReminderLog.tenant_id == tenant_id,
        ARReminderLog.company_id == company_id,
    ).first()
    if not reminder:
        raise HTTPException(status_code=404, detail="Reminder not found")
    if reminder.status not in ("DRAFT", "NEEDS_EMAIL", "REJECTED"):
        raise HTTPException(status_code=400, detail="Only draft or rejected reminders can be edited")
    allowed = {"recipient_email", "subject", "message"}
    if set(data.keys()) - allowed:
        raise HTTPException(status_code=400, detail="Only recipient_email, subject and message can be edited")
    for key in allowed:
        if key in data:
            value = data[key]
            if not isinstance(value, str) or not value.strip():
                raise HTTPException(status_code=400, detail=f"{key} must not be empty")
            setattr(reminder, key, value.strip())
    if reminder.recipient_email:
        reminder.status = "DRAFT"
    db.commit()
    db.refresh(reminder)
    return {"message": "Reminder draft updated", "reminder": _serialize_reminder(reminder)}


@router.post("/reminders/{reminder_id}/approve")
def approve_ar_reminder(
    reminder_id: int,
    tenant_id: int,
    company_id: int,
    action_by: str = "",
    scope: Scope = Depends(get_scope),
    db: Session = Depends(get_db),
):
    reminder = db.query(ARReminderLog).filter(
        ARReminderLog.id == reminder_id,
        ARReminderLog.tenant_id == tenant_id,
        ARReminderLog.company_id == company_id,
    ).first()
    if not reminder:
        raise HTTPException(status_code=404, detail="Reminder not found")
    if reminder.status != "DRAFT":
        raise HTTPException(status_code=400, detail="Only complete draft reminders can be approved")
    if not reminder.recipient_email:
        raise HTTPException(status_code=400, detail="Recipient email is required before approval")
    reminder.status = "APPROVED"
    reminder.approved_by = scope.actor
    reminder.approved_at = datetime.utcnow()
    reminder.rejected_by = None
    reminder.rejected_at = None
    reminder.rejection_reason = None
    db.commit()
    db.refresh(reminder)
    return {"message": "Reminder approved. It has not been sent.", "reminder": _serialize_reminder(reminder)}


@router.post("/reminders/{reminder_id}/reject")
def reject_ar_reminder(
    reminder_id: int,
    tenant_id: int,
    company_id: int,
    action_by: str = "",
    scope: Scope = Depends(get_scope),
    reason: str = "",
    db: Session = Depends(get_db),
):
    reminder = db.query(ARReminderLog).filter(
        ARReminderLog.id == reminder_id,
        ARReminderLog.tenant_id == tenant_id,
        ARReminderLog.company_id == company_id,
    ).first()
    if not reminder:
        raise HTTPException(status_code=404, detail="Reminder not found")
    if reminder.status not in ("DRAFT", "NEEDS_EMAIL"):
        raise HTTPException(status_code=400, detail="This reminder cannot be rejected in its current status")
    if not reason.strip():
        raise HTTPException(status_code=400, detail="A rejection reason is required")
    reminder.status = "REJECTED"
    reminder.rejected_by = scope.actor
    reminder.rejected_at = datetime.utcnow()
    reminder.rejection_reason = reason.strip()
    db.commit()
    db.refresh(reminder)
    return {"message": "Reminder rejected", "reminder": _serialize_reminder(reminder)}


@router.post("/reminders/{reminder_id}/send")
def send_approved_ar_reminder(
    reminder_id: int,
    tenant_id: int,
    company_id: int,
    db: Session = Depends(get_db),
):
    reminder = db.query(ARReminderLog).filter(
        ARReminderLog.id == reminder_id,
        ARReminderLog.tenant_id == tenant_id,
        ARReminderLog.company_id == company_id,
    ).first()
    if not reminder:
        raise HTTPException(status_code=404, detail="Reminder not found")
    if reminder.status != "APPROVED":
        raise HTTPException(status_code=400, detail="Only approved reminders can be sent")
    required = ["SMTP_HOST", "SMTP_PORT", "SMTP_USERNAME", "SMTP_PASSWORD", "SMTP_FROM_EMAIL"]
    missing = [name for name in required if not os.getenv(name)]
    if missing:
        raise HTTPException(status_code=503, detail="Email is not configured. Missing settings: " + ", ".join(missing))
    if not reminder.recipient_email:
        raise HTTPException(status_code=400, detail="Recipient email is missing")

    email = EmailMessage()
    email["Subject"] = reminder.subject
    email["From"] = os.getenv("SMTP_FROM_EMAIL")
    email["To"] = reminder.recipient_email
    email.set_content(reminder.message)
    try:
        port = int(os.getenv("SMTP_PORT", "587"))
        with smtplib.SMTP(os.getenv("SMTP_HOST"), port, timeout=30) as server:
            server.starttls()
            server.login(os.getenv("SMTP_USERNAME"), os.getenv("SMTP_PASSWORD"))
            server.send_message(email)
        reminder.status = "SENT"
        reminder.sent_at = datetime.utcnow()
        reminder.send_error = None
        db.commit()
        db.refresh(reminder)
        return {"message": "Approved reminder email sent", "reminder": _serialize_reminder(reminder)}
    except Exception as exc:
        db.rollback()
        reminder = db.query(ARReminderLog).filter(
            ARReminderLog.id == reminder_id,
            ARReminderLog.tenant_id == tenant_id,
            ARReminderLog.company_id == company_id,
        ).first()
        reminder.status = "SEND_FAILED"
        reminder.send_error = str(exc)[:2000]
        db.commit()
        raise HTTPException(status_code=502, detail="Email sending failed: " + str(exc))
