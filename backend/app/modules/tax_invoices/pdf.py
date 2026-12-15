from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from xml.sax.saxutils import escape

SUPPLY_LABEL = {
    "INTRA": "Intra-state supply (CGST + SGST)",
    "INTER": "Inter-state supply (IGST)",
    "EXPORT_LUT": "Export of services under LUT without payment of IGST",
    "EXPORT_IGST": "Export of services with payment of IGST",
}


def _e(v) -> str:
    return escape(str(v)) if v is not None else "-"


def render(company, inv) -> BytesIO:
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15*mm, rightMargin=15*mm, topMargin=15*mm, bottomMargin=15*mm)
    st = getSampleStyleSheet()
    right = ParagraphStyle("r", parent=st["Normal"], alignment=TA_RIGHT)
    small = ParagraphStyle("s", parent=st["Normal"], fontSize=8)
    cur = inv.currency
    story = [
        Paragraph(_e(company.legal_name or company.name), st["Title"]),
        Paragraph(f"{_e(company.registered_address)}<br/>GSTIN: {_e(company.gstin)} &nbsp; PAN: {_e(company.pan)}", small),
        Spacer(1, 6),
        Paragraph("TAX INVOICE" if not inv.supply_type.startswith("EXPORT") else "TAX INVOICE (EXPORT)", ParagraphStyle("h", parent=st["Heading1"], alignment=TA_RIGHT)),
    ]
    info = [
        [Paragraph(f"<b>Invoice No:</b> {_e(inv.invoice_number)}", st["Normal"]), Paragraph(f"<b>Date:</b> {inv.invoice_date}", st["Normal"])],
        [Paragraph(f"<b>Bill to:</b> {_e(inv.client_name)}<br/>{_e(inv.billing_address).replace(chr(10), '<br/>')}", st["Normal"]),
         Paragraph(f"<b>Due:</b> {inv.due_date}<br/><b>Place of supply:</b> {_e(inv.place_of_supply)}<br/><b>Client GSTIN:</b> {_e(inv.client_gstin)}<br/><b>PO:</b> {_e(inv.po_reference)}", st["Normal"])],
    ]
    t = Table(info, colWidths=[95*mm, 85*mm]); t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story += [t, Spacer(1, 8)]
    rows = [["#", "Description", "SAC", "Qty", "Rate", "Taxable", "GST %", "Tax", "Total"]]
    for l in inv.lines:
        rows.append([l.line_no, Paragraph(_e(l.description), small), l.sac, f"{l.quantity:g}", f"{l.unit_price:,.2f}",
                     f"{l.taxable_value:,.2f}", f"{l.gst_rate:g}", f"{(l.cgst + l.sgst + l.igst):,.2f}", f"{l.line_total:,.2f}"])
    items = Table(rows, colWidths=[7*mm, 55*mm, 15*mm, 12*mm, 20*mm, 22*mm, 12*mm, 18*mm, 22*mm], repeatRows=1)
    items.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F2937")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                               ("FONTSIZE", (0, 0), (-1, -1), 7.5), ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#D1D5DB")),
                               ("ALIGN", (3, 1), (-1, -1), "RIGHT"), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story += [items, Spacer(1, 8)]
    totals = [["Taxable value", f"{cur} {inv.taxable_total:,.2f}"]]
    if inv.cgst_total:
        totals += [["CGST", f"{cur} {inv.cgst_total:,.2f}"], ["SGST", f"{cur} {inv.sgst_total:,.2f}"]]
    if inv.igst_total:
        totals.append(["IGST", f"{cur} {inv.igst_total:,.2f}"])
    totals.append(["Invoice total", f"{cur} {inv.grand_total:,.2f}"])
    if cur != "INR":
        totals.append([f"INR equivalent @ {inv.exchange_rate}", f"INR {inv.grand_total_base:,.2f}"])
    tt = Table(totals, colWidths=[130*mm, 50*mm])
    tt.setStyle(TableStyle([("ALIGN", (1, 0), (1, -1), "RIGHT"), ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold")]))
    story += [tt, Spacer(1, 8), Paragraph(SUPPLY_LABEL.get(inv.supply_type, ""), small)]
    if inv.supply_type == "EXPORT_LUT":
        story.append(Paragraph(f"Supply meant for export under LUT {_e(company.lut_number)} without payment of IGST.", small))
    if inv.irn:
        story.append(Paragraph(f"IRN: {_e(inv.irn)} &nbsp; Ack: {_e(inv.irn_ack_no)} ({inv.irn_ack_date})", small))
    story.append(Paragraph("Reverse charge: No", small))
    if inv.notes:
        story += [Spacer(1, 6), Paragraph(f"<b>Notes:</b> {_e(inv.notes)}", small)]
    doc.build(story)
    buf.seek(0)
    return buf
