from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
import re
from io import BytesIO

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session, joinedload
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT, TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle

from app.core.deps import Scope, get_scope
from app.database import get_db
from app.shared.models import Company
from app.modules.foundation.models import ServiceItem
from app.modules.foundation.services import check_maker, tax_rule
from app.modules.client_management.models import Client
from app.modules.proforma_invoices.models import ProformaInvoice, ProformaInvoiceLine
from app.modules.proforma_invoices.schemas import ProformaCreate, ProformaStatusUpdate

router = APIRouter(prefix="/api/proforma-invoices", tags=["Proforma Invoices"])
CENT = Decimal("0.01")


def money(value):
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def financial_year_code(value: date) -> str:
    start_year = value.year if value.month >= 4 else value.year - 1
    return f"{str(start_year)[-2:]}{str(start_year + 1)[-2:]}"


def serialize_invoice(invoice):
    return {
        "id": invoice.id,
        "invoice_number": invoice.invoice_number,
        "tenant_id": invoice.tenant_id,
        "company_id": invoice.company_id,
        "client_id": invoice.client_id,
        "client_name": invoice.client_name,
        "billing_address": invoice.billing_address,
        "billing_email": invoice.billing_email,
        "client_gstin": invoice.client_gstin,
        "issue_date": invoice.issue_date.isoformat() if invoice.issue_date else None,
        "valid_until": invoice.valid_until.isoformat() if invoice.valid_until else None,
        "currency": invoice.currency,
        "reference": invoice.reference,
        "payment_terms": invoice.payment_terms,
        "notes": invoice.notes,
        "subtotal": str(invoice.subtotal),
        "discount_total": str(invoice.discount_total),
        "estimated_tax_total": str(invoice.estimated_tax_total),
        "total_amount": str(invoice.total_amount),
        "status": invoice.status,
        "submitted_by": invoice.submitted_by,
        "submitted_at": invoice.submitted_at.isoformat() if invoice.submitted_at else None,
        "approved_by": invoice.approved_by,
        "approved_at": invoice.approved_at.isoformat() if invoice.approved_at else None,
        "rejected_by": invoice.rejected_by,
        "rejected_at": invoice.rejected_at.isoformat() if invoice.rejected_at else None,
        "rejection_reason": invoice.rejection_reason,
        "issued_by": invoice.issued_by,
        "issued_at": invoice.issued_at.isoformat() if invoice.issued_at else None,
        "created_at": invoice.created_at.isoformat() if invoice.created_at else None,
        "lines": [{
            "id": line.id,
            "service_item_id": line.service_item_id,
            "sac": line.sac,
            "gst_rule_code": line.gst_rule_code,
            "description": line.description,
            "quantity": str(line.quantity),
            "unit_price": str(line.unit_price),
            "discount_amount": str(line.discount_amount),
            "tax_rate": str(line.tax_rate),
            "tax_amount": str(line.tax_amount),
            "line_total": str(line.line_total),
        } for line in invoice.lines],
    }


def get_scoped_invoice(db, invoice_id, tenant_id, company_id):
    invoice = db.query(ProformaInvoice).options(joinedload(ProformaInvoice.lines)).filter(
        ProformaInvoice.id == invoice_id,
        ProformaInvoice.tenant_id == tenant_id,
        ProformaInvoice.company_id == company_id,
    ).first()
    if not invoice:
        raise HTTPException(status_code=404, detail="Proforma invoice not found")
    return invoice


@router.post("/")
def create_proforma(data: ProformaCreate, tenant_id: int, company_id: int, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    company = db.query(Company).filter(Company.id == company_id, Company.tenant_id == tenant_id).first()
    if not company:
        raise HTTPException(status_code=404, detail="Company not found for this tenant")

    client = db.query(Client).options(
        joinedload(Client.billing_profile), joinedload(Client.tax_profile)
    ).filter(
        Client.id == data.client_id,
        Client.tenant_id == tenant_id,
        Client.company_id == company_id,
    ).first()
    if not client:
        raise HTTPException(status_code=404, detail="Client not found for this company")

    if data.valid_until and data.valid_until < data.issue_date:
        raise HTTPException(status_code=400, detail="Validity date cannot be before issue date")

    subtotal = Decimal("0")
    discount_total = Decimal("0")
    tax_total = Decimal("0")
    line_rows = []

    for item in data.lines:
        svc = None
        description = (item.description or "").strip()
        tax_rate = item.tax_rate
        if item.service_item_id is not None:
            svc = db.query(ServiceItem).filter(ServiceItem.id == item.service_item_id, ServiceItem.company_id == company_id).first()
            if not svc or not svc.is_active:
                raise HTTPException(status_code=422, detail=f"Service {item.service_item_id} not found or inactive")
            description = description or svc.name
            tax_rate = Decimal(tax_rule(db, scope, svc.gst_rule_code, data.issue_date).rate)
        if not description:
            raise HTTPException(status_code=422, detail="Each line needs a service or a description")
        gross = money(item.quantity * item.unit_price)
        discount = money(item.discount_amount)
        if discount > gross:
            raise HTTPException(status_code=400, detail=f"Discount cannot exceed line amount for: {description}")
        taxable = money(gross - discount)
        tax = money(taxable * tax_rate / Decimal("100"))
        line_total = money(taxable + tax)
        subtotal += gross
        discount_total += discount
        tax_total += tax
        line_rows.append({
            "service_item_id": svc.id if svc else None,
            "sac": svc.sac if svc else None,
            "gst_rule_code": svc.gst_rule_code if svc else None,
            "description": description,
            "quantity": item.quantity,
            "unit_price": item.unit_price,
            "discount_amount": discount,
            "tax_rate": tax_rate,
            "tax_amount": tax,
            "line_total": line_total,
        })

    subtotal = money(subtotal)
    discount_total = money(discount_total)
    tax_total = money(tax_total)
    total = money(subtotal - discount_total + tax_total)

    billing = client.billing_profile
    tax_profile = client.tax_profile
    invoice = ProformaInvoice(
        tenant_id=tenant_id,
        company_id=company_id,
        client_id=client.id,
        invoice_number="PENDING",
        issue_date=data.issue_date,
        valid_until=data.valid_until,
        currency=(data.currency or (billing.currency if billing else "INR")).upper(),
        reference=data.reference,
        payment_terms=data.payment_terms,
        notes=data.notes,
        client_name=client.legal_name,
        billing_address=(billing.billing_address if billing else None),
        billing_email=(billing.billing_email if billing else None),
        client_gstin=(tax_profile.gstin if tax_profile else None),
        subtotal=subtotal,
        discount_total=discount_total,
        estimated_tax_total=tax_total,
        total_amount=total,
        status="DRAFT",
    )
    invoice.lines = [ProformaInvoiceLine(**row) for row in line_rows]
    db.add(invoice)
    db.flush()

    company_prefix = re.sub(r"[^A-Z]", "", company.name.upper())[:3] or "COM"
    invoice.invoice_number = f"{company_prefix}-PI-{financial_year_code(data.issue_date)}-{invoice.id:04d}"
    db.commit()
    db.refresh(invoice)
    return serialize_invoice(invoice)


@router.get("/")
def list_proformas(tenant_id: int, company_id: int, db: Session = Depends(get_db)):
    invoices = db.query(ProformaInvoice).options(joinedload(ProformaInvoice.lines)).filter(
        ProformaInvoice.tenant_id == tenant_id,
        ProformaInvoice.company_id == company_id,
    ).order_by(ProformaInvoice.created_at.desc()).all()
    return [serialize_invoice(invoice) for invoice in invoices]


@router.get("/{invoice_id}")
def get_proforma(invoice_id: int, tenant_id: int, company_id: int, db: Session = Depends(get_db)):
    return serialize_invoice(get_scoped_invoice(db, invoice_id, tenant_id, company_id))



@router.get("/{invoice_id}/pdf")
def download_proforma_pdf(invoice_id: int, tenant_id: int, company_id: int, db: Session = Depends(get_db)):
    invoice = get_scoped_invoice(db, invoice_id, tenant_id, company_id)
    if invoice.status not in {"APPROVED", "ISSUED"}:
        raise HTTPException(status_code=400, detail="PDF is available only after the proforma is approved")

    company = db.query(Company).filter(
        Company.id == company_id, Company.tenant_id == tenant_id
    ).first()
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=A4, rightMargin=18*mm, leftMargin=18*mm,
        topMargin=18*mm, bottomMargin=18*mm
    )
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="RightSmall", parent=styles["Normal"], alignment=TA_RIGHT, fontSize=8))
    styles.add(ParagraphStyle(name="CenterNotice", parent=styles["Normal"], alignment=TA_CENTER, fontSize=9, textColor=colors.HexColor("#9A3412")))
    story = []
    company_name = company.name if company else "Company"
    story.append(Paragraph(company_name, styles["Title"]))
    story.append(Paragraph("PROFORMA INVOICE", ParagraphStyle(name="PFTitle", parent=styles["Heading1"], alignment=TA_RIGHT)))
    story.append(Paragraph("NOT A TAX INVOICE", styles["CenterNotice"]))
    story.append(Spacer(1, 10))
    details = [
        [Paragraph(f"<b>Proforma No:</b> {invoice.invoice_number}", styles["Normal"]),
         Paragraph(f"<b>Issue Date:</b> {invoice.issue_date}", styles["Normal"])],
        [Paragraph(f"<b>Client:</b> {invoice.client_name}", styles["Normal"]),
         Paragraph(f"<b>Valid Until:</b> {invoice.valid_until or '-'}", styles["Normal"])],
        [Paragraph(f"<b>Billing Address:</b><br/>{(invoice.billing_address or '-').replace(chr(10), '<br/>')}", styles["Normal"]),
         Paragraph(f"<b>Billing Email:</b><br/>{invoice.billing_email or '-'}", styles["Normal"])],
        [Paragraph(f"<b>Client GSTIN:</b> {invoice.client_gstin or '-'}", styles["Normal"]),
         Paragraph(f"<b>Reference:</b> {invoice.reference or '-'}", styles["Normal"])],
    ]
    info = Table(details, colWidths=[85*mm, 85*mm])
    info.setStyle(TableStyle([("VALIGN",(0,0),(-1,-1),"TOP"),("BOTTOMPADDING",(0,0),(-1,-1),7)]))
    story.append(info)
    story.append(Spacer(1, 12))
    rows = [["Description", "Qty", "Unit Price", "Discount", "Est. Tax", "Line Total"]]
    for line in invoice.lines:
        rows.append([
            Paragraph(line.description + (f" <font size=7 color='#667085'>(SAC {line.sac})</font>" if line.sac else ""), styles["BodyText"]), str(line.quantity),
            f"{invoice.currency} {line.unit_price:,.2f}", f"{invoice.currency} {line.discount_amount:,.2f}",
            f"{line.tax_rate}% / {invoice.currency} {line.tax_amount:,.2f}",
            f"{invoice.currency} {line.line_total:,.2f}"
        ])
    items = Table(rows, colWidths=[54*mm, 15*mm, 25*mm, 22*mm, 27*mm, 27*mm], repeatRows=1)
    items.setStyle(TableStyle([
        ("BACKGROUND",(0,0),(-1,0),colors.HexColor("#1F2937")),
        ("TEXTCOLOR",(0,0),(-1,0),colors.white),("FONTNAME",(0,0),(-1,0),"Helvetica-Bold"),
        ("FONTSIZE",(0,0),(-1,-1),7),("GRID",(0,0),(-1,-1),0.35,colors.HexColor("#D1D5DB")),
        ("VALIGN",(0,0),(-1,-1),"TOP"),("ALIGN",(1,1),(-1,-1),"RIGHT"),
        ("ROWBACKGROUNDS",(0,1),(-1,-1),[colors.white,colors.HexColor("#F9FAFB")]),
        ("LEFTPADDING",(0,0),(-1,-1),5),("RIGHTPADDING",(0,0),(-1,-1),5),
        ("TOPPADDING",(0,0),(-1,-1),6),("BOTTOMPADDING",(0,0),(-1,-1),6),
    ]))
    story.append(items)
    story.append(Spacer(1, 12))
    totals = [
        ["Subtotal", f"{invoice.currency} {invoice.subtotal:,.2f}"],
        ["Discount", f"{invoice.currency} {invoice.discount_total:,.2f}"],
        ["Estimated Tax", f"{invoice.currency} {invoice.estimated_tax_total:,.2f}"],
        ["Estimated Total", f"{invoice.currency} {invoice.total_amount:,.2f}"],
    ]
    total_table = Table(totals, colWidths=[125*mm, 45*mm], hAlign="RIGHT")
    total_table.setStyle(TableStyle([
        ("ALIGN",(1,0),(1,-1),"RIGHT"),("FONTNAME",(0,-1),(-1,-1),"Helvetica-Bold"),
        ("LINEABOVE",(0,-1),(-1,-1),0.8,colors.HexColor("#1F2937")),
        ("TOPPADDING",(0,0),(-1,-1),5),("BOTTOMPADDING",(0,0),(-1,-1),5)
    ]))
    story.append(total_table)
    if invoice.payment_terms:
        story.append(Spacer(1, 10))
        story.append(Paragraph(f"<b>Payment Terms:</b> {invoice.payment_terms}", styles["Normal"]))
    if invoice.notes:
        story.append(Spacer(1, 8))
        story.append(Paragraph(f"<b>Notes:</b> {invoice.notes}", styles["Normal"]))
    story.append(Spacer(1, 18))
    story.append(Paragraph("This document is a proforma estimate only and is not a tax invoice. Taxes shown are estimates.", styles["CenterNotice"]))
    doc.build(story)
    buffer.seek(0)
    filename = f"{invoice.invoice_number}.pdf"
    return StreamingResponse(
        buffer, media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{filename}"'}
    )

@router.patch("/{invoice_id}/status")
def update_proforma_status(invoice_id: int, data: ProformaStatusUpdate, tenant_id: int, company_id: int, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    invoice = get_scoped_invoice(db, invoice_id, tenant_id, company_id)
    requested = data.status.strip().upper()
    actor = scope.actor
    allowed = {
        "DRAFT": {"PENDING_APPROVAL", "CANCELLED"},
        "PENDING_APPROVAL": {"DRAFT", "APPROVED", "REJECTED", "CANCELLED"},
        "APPROVED": {"ISSUED", "CANCELLED"},
        "REJECTED": {"PENDING_APPROVAL", "CANCELLED"},
        "ISSUED": {"CANCELLED"},
    }
    if requested not in allowed.get(invoice.status, set()):
        raise HTTPException(status_code=400, detail=f"Cannot change status from {invoice.status} to {requested}")

    now = datetime.utcnow()
    if requested == "PENDING_APPROVAL":
        invoice.submitted_by = actor
        invoice.submitted_at = now
        invoice.rejected_by = None
        invoice.rejected_at = None
        invoice.rejection_reason = None
    elif requested == "APPROVED":
        scope.require("APPROVER", "FINANCE_REVIEWER")
        check_maker(db, scope, invoice.submitted_by, "PROFORMA", "Maker-checker: you cannot approve a proforma you submitted",
                    {"proforma": invoice.invoice_number})
        invoice.approved_by = actor
        invoice.approved_at = now
        invoice.rejected_by = None
        invoice.rejected_at = None
        invoice.rejection_reason = None
    elif requested == "REJECTED":
        if not data.reason or not data.reason.strip():
            raise HTTPException(status_code=400, detail="A rejection reason is required")
        invoice.rejected_by = actor
        invoice.rejected_at = now
        invoice.rejection_reason = data.reason.strip()
    elif requested == "ISSUED":
        if invoice.status != "APPROVED":
            raise HTTPException(status_code=400, detail="Only approved proforma invoices can be issued")
        invoice.issued_by = actor
        invoice.issued_at = now

    invoice.status = requested
    db.commit()
    db.refresh(invoice)
    return {"message": "Proforma status updated", "status": invoice.status}
