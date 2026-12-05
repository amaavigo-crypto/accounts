from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy.orm import joinedload, Session

from app.modules.accounts_receivable.models import ARInvoice, ARReminderLog

REMINDER_STAGES = [
    (-7, "PRE_DUE_7"),
    (-3, "PRE_DUE_3"),
    (0, "DUE_TODAY"),
    (3, "OVERDUE_3"),
    (7, "OVERDUE_7"),
    (15, "OVERDUE_15"),
    (30, "OVERDUE_30"),
    (60, "OVERDUE_60"),
    (90, "OVERDUE_90"),
]


def build_reminder_message(invoice: ARInvoice, stage: str, days_overdue: int):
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
        f"Dear {client_name},\n\n"
        f"{opening}\n\n"
        f"Invoice number: {invoice.invoice_number}\n"
        f"Invoice date: {invoice_date}\n"
        f"Due date: {due_date}\n"
        f"Outstanding amount: {amount}\n\n"
        "If you have already made the payment, please ignore this reminder and share the payment reference "
        "so we can update our records. If you need any clarification, please contact our accounts team.\n\n"
        "Regards,\nAccounts Team"
    )
    subject = f"{stage.replace('_', ' ').title()}: {invoice.invoice_number}"
    return subject, message


def generate_reminder_drafts(
    db: Session,
    tenant_id: int,
    company_id: int,
    target_date: date | None = None,
):
    target_date = target_date or date.today()
    invoices = db.query(ARInvoice).options(
        joinedload(ARInvoice.client)
    ).filter(
        ARInvoice.tenant_id == tenant_id,
        ARInvoice.company_id == company_id,
        ARInvoice.outstanding_amount > 0,
        ARInvoice.status != "CANCELLED",
    ).all()

    created = []
    try:
        for invoice in invoices:
            days_overdue = (target_date - invoice.due_date).days
            profile = invoice.client.billing_profile if invoice.client else None
            recipient = None
            if profile:
                recipient = profile.accounts_email or profile.billing_email

            for offset, stage in REMINDER_STAGES:
                stage_date = invoice.due_date + timedelta(days=offset)
                if stage_date > target_date:
                    continue

                exists = db.query(ARReminderLog.id).filter(
                    ARReminderLog.tenant_id == tenant_id,
                    ARReminderLog.company_id == company_id,
                    ARReminderLog.invoice_id == invoice.id,
                    ARReminderLog.reminder_stage == stage,
                ).first()
                if exists:
                    continue

                subject, message = build_reminder_message(invoice, stage, days_overdue)
                draft = ARReminderLog(
                    tenant_id=tenant_id,
                    company_id=company_id,
                    invoice_id=invoice.id,
                    reminder_stage=stage,
                    scheduled_for=stage_date,
                    recipient_email=recipient,
                    subject=subject,
                    message=message,
                    status="DRAFT" if recipient else "NEEDS_EMAIL",
                )
                db.add(draft)
                created.append(draft)

        db.commit()
        for item in created:
            db.refresh(item)
        return created
    except Exception:
        db.rollback()
        raise
