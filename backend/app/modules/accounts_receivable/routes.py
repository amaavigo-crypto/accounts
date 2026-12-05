from datetime import date, datetime, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.modules.client_management.models import Client
from app.modules.accounts_receivable.models import ARInvoice, ARReminderLog
from app.modules.accounts_receivable.schemas import ARInvoiceCreate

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


# FIN-009 reminder stages. These are draft-only; this module never sends email.
REMINDER_STAGES = [
    (-7, "PRE_DUE_7", "Payment reminder - 7 days until due"),
    (-3, "PRE_DUE_3", "Payment reminder - 3 days until due"),
    (0, "DUE_TODAY", "Payment due today"),
    (3, "OVERDUE_3", "Payment follow-up - 3 days overdue"),
    (7, "OVERDUE_7", "Payment follow-up - 7 days overdue"),
    (15, "OVERDUE_15", "Payment escalation - 15 days overdue"),
    (30, "OVERDUE_30", "Payment escalation - 30 days overdue"),
    (60, "OVERDUE_60", "Critical overdue payment - 60 days"),
    (90, "OVERDUE_90", "Critical overdue payment - 90 days"),
]


def _reminder_message(invoice: ARInvoice, stage: str, days_overdue: int):
    client_name = invoice.client_name or "Client"
    amount = f"{invoice.currency} {Decimal(str(invoice.outstanding_amount or 0)):,.2f}"
    invoice_date = invoice.invoice_date.strftime("%d %b %Y")
    due_date = invoice.due_date.strftime("%d %b %Y")

    if days_overdue < 0:
        opening = f"This is a courteous reminder that invoice {invoice.invoice_number} is approaching its due date."
    elif days_overdue == 0:
        opening = f"This is a reminder that invoice {invoice.invoice_number} is due today."
    else:
        opening = f"Our records show that invoice {invoice.invoice_number} is overdue by {days_overdue} days."

    message = (
        f"Dear {client_name},\\n\\n"
        f"{opening}\\n\\n"
        f"Invoice number: {invoice.invoice_number}\\n"
        f"Invoice date: {invoice_date}\\n"
        f"Due date: {due_date}\\n"
        f"Outstanding amount: {amount}\\n\\n"
        "If you have already made the payment, please ignore this reminder and share the payment reference "
        "so we can update our records. If you need any clarification, please contact our accounts team.\\n\\n"
        "Regards,\\nAccounts Team"
    )
    subject = f"{stage.replace('_', ' ').title()}: {invoice.invoice_number}"
    return subject, message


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
    Generate any due collection reminder drafts up to run_date.
    Safe to run repeatedly: one draft per invoice and reminder stage.
    No email is sent by this endpoint.
    """
    target_date = run_date or date.today()
    invoices = _invoice_query(db, tenant_id, company_id).filter(
        ARInvoice.outstanding_amount > 0,
        ARInvoice.status != "CANCELLED"
    ).all()

    created = []
    for invoice in invoices:
        days_overdue = (target_date - invoice.due_date).days
        profile = invoice.client.billing_profile if invoice.client else None
        recipient = None
        if profile:
            recipient = profile.accounts_email or profile.billing_email

        for offset, stage, _label in REMINDER_STAGES:
            stage_date = invoice.due_date + timedelta(days=offset)
            if stage_date > target_date:
                continue

            exists = db.query(ARReminderLog.id).filter(
                ARReminderLog.tenant_id == tenant_id,
                ARReminderLog.company_id == company_id,
                ARReminderLog.invoice_id == invoice.id,
                ARReminderLog.reminder_stage == stage
            ).first()
            if exists:
                continue

            subject, message = _reminder_message(invoice, stage, days_overdue)
            draft = ARReminderLog(
                tenant_id=tenant_id,
                company_id=company_id,
                invoice_id=invoice.id,
                reminder_stage=stage,
                scheduled_for=stage_date,
                recipient_email=recipient,
                subject=subject,
                message=message,
                status="DRAFT" if recipient else "NEEDS_EMAIL"
            )
            db.add(draft)
            created.append(draft)

    db.commit()
    for item in created:
        db.refresh(item)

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
