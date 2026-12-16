from datetime import date, timedelta
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.audit import audit, raise_exception
from app.core.deps import Scope
from app.core.money import ZERO, money
from app.modules.accounts_receivable.models import ARInvoice
from app.modules.client_management.models import Client
from app.modules.foundation.models import ServiceItem
from app.modules.foundation.services import (
    account_by_role, check_approval, ensure_period_open, get_company, next_number, now, tax_rule,
)
from app.modules.ledger.services import Line, build_journal
from app.modules.parties import party_ledger_name
from app.modules.tax_invoices.gst import decide_supply, split_tax
from app.modules.tax_invoices.models import CreditNote, TaxInvoice, TaxInvoiceLine


def _client(db: Session, scope: Scope, client_id: int, must_be_active: bool = True) -> Client:
    c = db.query(Client).filter(Client.id == client_id, Client.company_id == scope.company_id).first()
    if not c:
        raise HTTPException(status_code=404, detail="Client not found in this company")
    if must_be_active and c.status != "ACTIVE":
        raise HTTPException(status_code=422, detail="Client is not ACTIVE (complete KYC, finance approval and Tally mapping)")
    return c


def build_draft(db: Session, scope: Scope, data, allow_inactive_client: bool = False) -> TaxInvoice:
    """allow_inactive_client: a person may prepare a draft while the client is still being set up. submit() checks again."""
    existing = db.query(TaxInvoice).filter(TaxInvoice.company_id == scope.company_id,
                                           TaxInvoice.billing_event_key == data.billing_event_key).first()
    if existing:
        return existing  # same billing event -> same invoice
    inv = TaxInvoice(tenant_id=scope.tenant_id, company_id=scope.company_id, billing_event_key=data.billing_event_key,
                     proforma_id=data.proforma_id, status="DRAFT", created_by=scope.actor)
    _fill(db, scope, inv, data, allow_inactive_client)
    db.add(inv)
    db.flush()
    audit(db, scope, "TAX_INVOICE_DRAFTED", "tax_invoice", inv.id, {"total": inv.grand_total, "supply": inv.supply_type})
    return inv


def update_draft(db: Session, scope: Scope, inv: TaxInvoice, data) -> TaxInvoice:
    """Replaces the contents of a draft. Whoever edits becomes the maker, so they cannot approve their own change."""
    if inv.status != "DRAFT":
        raise HTTPException(status_code=409, detail="Only drafts can be edited")
    before = {"total": str(inv.grand_total), "created_by": inv.created_by}
    inv.lines.clear()
    db.flush()
    _fill(db, scope, inv, data, allow_inactive_client=True)
    inv.created_by, inv.rejected_reason = scope.actor, None
    db.flush()
    audit(db, scope, "TAX_INVOICE_EDITED", "tax_invoice", inv.id, {"before": before, "total": inv.grand_total})
    return inv


def _fill(db: Session, scope: Scope, inv: TaxInvoice, data, allow_inactive_client: bool):
    company = get_company(db, scope)
    client = _client(db, scope, data.client_id, must_be_active=not allow_inactive_client)
    decision = decide_supply(company, client, data.invoice_date)
    currency = data.currency.upper()
    rate = Decimal("1") if currency == "INR" else data.exchange_rate
    if currency != "INR" and data.exchange_rate == 1:
        raise HTTPException(status_code=422, detail="Exchange rate required for foreign currency invoices")
    terms = client.credit_terms.payment_terms_days if client.credit_terms else 30
    b2b = bool(client.tax_profile and client.tax_profile.gstin)
    irn_required = bool(company.einvoice_applicable) and (b2b or decision.supply_type.startswith("EXPORT"))
    for field, value in dict(
        client_id=client.id,
        invoice_date=data.invoice_date, due_date=data.due_date or data.invoice_date + timedelta(days=terms),
        supply_type=decision.supply_type, place_of_supply=decision.place_of_supply,
        client_name=client.legal_name, client_gstin=client.tax_profile.gstin if client.tax_profile else None,
        billing_address=client.billing_profile.billing_address if client.billing_profile else None,
        currency=currency, exchange_rate=rate, po_reference=data.po_reference, notes=data.notes,
        irn_required="YES" if irn_required else "NO",
    ).items():
        setattr(inv, field, value)
    if inv.due_date < inv.invoice_date:
        raise HTTPException(status_code=422, detail="Due date before invoice date")
    totals = dict(taxable=ZERO, cgst=ZERO, sgst=ZERO, igst=ZERO)
    for i, ln in enumerate(data.lines, start=1):
        svc = db.query(ServiceItem).filter(ServiceItem.id == ln.service_item_id, ServiceItem.company_id == scope.company_id,
                                           ServiceItem.is_active.is_(True)).first()
        if not svc:
            raise HTTPException(status_code=422, detail=f"Service item {ln.service_item_id} not found or inactive")
        rule = tax_rule(db, scope, svc.gst_rule_code, data.invoice_date)
        gross = money(ln.quantity * ln.unit_price)
        disc = money(ln.discount)
        if disc > gross:
            raise HTTPException(status_code=422, detail=f"Discount exceeds line {i} value")
        taxable = gross - disc
        cgst, sgst, igst = split_tax(taxable, Decimal(rule.rate), decision.supply_type)
        inv.lines.append(TaxInvoiceLine(
            line_no=i, service_item_id=svc.id, description=(ln.description or svc.name).strip(), sac=svc.sac,
            quantity=ln.quantity, unit_price=ln.unit_price, discount=disc, taxable_value=taxable,
            gst_rule_id=rule.id, gst_rate=rule.rate, cgst=cgst, sgst=sgst, igst=igst,
            line_total=taxable + cgst + sgst + igst, revenue_account_id=svc.revenue_account_id,
            cost_centre=ln.cost_centre))
        totals["taxable"] += taxable; totals["cgst"] += cgst; totals["sgst"] += sgst; totals["igst"] += igst
    inv.taxable_total, inv.cgst_total, inv.sgst_total, inv.igst_total = totals["taxable"], totals["cgst"], totals["sgst"], totals["igst"]
    inv.grand_total = sum(totals.values(), ZERO)
    inv.grand_total_base = _base_total(inv)


def _to_base(inv, amount) -> Decimal:
    return money(Decimal(amount) * Decimal(inv.exchange_rate))


def _base_total(inv) -> Decimal:
    total = ZERO
    for l in inv.lines:
        total += _to_base(inv, l.taxable_value)
    for t in (inv.cgst_total, inv.sgst_total, inv.igst_total):
        total += _to_base(inv, t)
    return total


def submit(db, scope, inv: TaxInvoice):
    if inv.status != "DRAFT":
        raise HTTPException(status_code=409, detail=f"Invoice is {inv.status}")
    _client(db, scope, inv.client_id)
    inv.status, inv.submitted_at = "PENDING_APPROVAL", now()
    audit(db, scope, "TAX_INVOICE_SUBMITTED", "tax_invoice", inv.id)


def approve(db, scope, inv: TaxInvoice):
    if inv.status != "PENDING_APPROVAL":
        raise HTTPException(status_code=409, detail=f"Invoice is {inv.status}")
    check_approval(db, scope, "TAX_INVOICE", inv.grand_total_base, inv.created_by)
    inv.status, inv.approved_by, inv.approved_at = "APPROVED", scope.actor, now()
    audit(db, scope, "TAX_INVOICE_APPROVED", "tax_invoice", inv.id)


def reject(db, scope, inv: TaxInvoice, reason: str):
    if inv.status != "PENDING_APPROVAL":
        raise HTTPException(status_code=409, detail=f"Invoice is {inv.status}")
    scope.require("APPROVER", "FINANCE_REVIEWER")
    inv.status, inv.rejected_reason = "DRAFT", reason
    audit(db, scope, "TAX_INVOICE_REJECTED", "tax_invoice", inv.id, {"reason": reason})


def issue(db, scope, inv: TaxInvoice):
    """Assigns the number, books the sales journal, opens the AR item and
    queues Tally — all in one DB transaction."""
    if inv.status != "APPROVED":
        raise HTTPException(status_code=409, detail="Only APPROVED invoices can be issued")
    if inv.irn_required == "YES" and not inv.irn:
        raise HTTPException(status_code=422, detail="E-invoice applies: register with IRP and record the IRN before issuing")
    ensure_period_open(db, scope, inv.invoice_date)
    if not inv.invoice_number:          # already reserved when the IRN was generated
        inv.invoice_number = next_number(db, scope, "TAX_INVOICE", inv.invoice_date)
    receivable = account_by_role(db, scope, "RECEIVABLE")
    party = party_ledger_name(db, scope, "CLIENT", inv.client_id)
    lines = [Line(account_id=receivable.id, debit=inv.grand_total_base, party_type="CLIENT", party_id=inv.client_id,
                  party_ledger_name=party, bill_reference=inv.invoice_number, bill_type="NEW")]
    for l in inv.lines:
        lines.append(Line(account_id=l.revenue_account_id, credit=_to_base(inv, l.taxable_value),
                          cost_centre=l.cost_centre, memo=f"{l.sac} {l.description}"[:255]))
    for role, amt in (("OUTPUT_CGST", inv.cgst_total), ("OUTPUT_SGST", inv.sgst_total), ("OUTPUT_IGST", inv.igst_total)):
        if amt:
            lines.append(Line(account_id=account_by_role(db, scope, role).id, credit=_to_base(inv, amt)))
    entry = build_journal(db, scope, entry_date=inv.invoice_date, lines=lines, voucher_type="Sales",
                          source_type="TAX_INVOICE", source_id=inv.id, source_reference=inv.invoice_number,
                          idempotency_key=f"TAX_INVOICE:{inv.id}", narration=f"Tax invoice {inv.invoice_number} - {inv.client_name}",
                          currency=inv.currency, exchange_rate=inv.exchange_rate, status="APPROVED",
                          approved_by=inv.approved_by)
    ar = ARInvoice(tenant_id=scope.tenant_id, company_id=scope.company_id, client_id=inv.client_id,
                   source_system="FIN007", source_reference=f"TAX_INVOICE:{inv.id}", invoice_number=inv.invoice_number,
                   invoice_date=inv.invoice_date, due_date=inv.due_date, currency=inv.currency,
                   client_name=inv.client_name, invoice_amount=inv.grand_total, amount_received=ZERO,
                   outstanding_amount=inv.grand_total, status="OPEN")
    db.add(ar)
    db.flush()
    inv.journal_id, inv.ar_invoice_id = entry.id, ar.id
    inv.status, inv.issued_by, inv.issued_at = "ISSUED", scope.actor, now()
    if inv.proforma_id:
        from app.modules.proforma_invoices.models import ProformaInvoice
        pf = db.query(ProformaInvoice).filter(ProformaInvoice.id == inv.proforma_id, ProformaInvoice.company_id == scope.company_id).first()
        if pf:
            pf.status = "CONVERTED"
    audit(db, scope, "TAX_INVOICE_ISSUED", "tax_invoice", inv.id, {"number": inv.invoice_number, "journal_id": entry.id})


# ---------------- Credit notes ----------------

def _credited(db, inv):
    notes = db.query(CreditNote).filter(CreditNote.tax_invoice_id == inv.id, CreditNote.status == "ISSUED").all()
    return (sum((n.taxable_value for n in notes), ZERO), sum((n.cgst for n in notes), ZERO),
            sum((n.sgst for n in notes), ZERO), sum((n.igst for n in notes), ZERO))


def draft_credit_note(db, scope, inv: TaxInvoice, data) -> CreditNote:
    existing = db.query(CreditNote).filter(CreditNote.company_id == scope.company_id,
                                           CreditNote.idempotency_key == data.idempotency_key).first()
    if existing:
        return existing
    if inv.status != "ISSUED":
        raise HTTPException(status_code=409, detail="Credit notes can only be raised against issued invoices")
    if data.note_date < inv.invoice_date:
        raise HTTPException(status_code=422, detail="Credit note cannot predate the invoice")
    pending = db.query(CreditNote).filter(CreditNote.tax_invoice_id == inv.id, CreditNote.status == "PENDING_APPROVAL").count()
    if pending:
        raise HTTPException(status_code=409, detail="Another credit note for this invoice is awaiting approval")
    c_tax, c_cgst, c_sgst, c_igst = _credited(db, inv)
    remaining = inv.taxable_total - c_tax
    tv = money(data.taxable_value)
    if tv > remaining:
        raise HTTPException(status_code=422, detail=f"Adjustment exceeds eligible amount ({remaining} remaining)")
    if tv == remaining:  # final note absorbs rounding
        cgst, sgst, igst = inv.cgst_total - c_cgst, inv.sgst_total - c_sgst, inv.igst_total - c_igst
    else:
        ratio = tv / inv.taxable_total
        cgst, sgst, igst = money(inv.cgst_total * ratio), money(inv.sgst_total * ratio), money(inv.igst_total * ratio)
    note = CreditNote(tenant_id=scope.tenant_id, company_id=scope.company_id, tax_invoice_id=inv.id,
                      idempotency_key=data.idempotency_key, note_date=data.note_date, reason=data.reason,
                      description=data.description, taxable_value=tv, cgst=cgst, sgst=sgst, igst=igst,
                      total=tv + cgst + sgst + igst, status="PENDING_APPROVAL", created_by=scope.actor)
    db.add(note)
    db.flush()
    fy_end_year = inv.invoice_date.year + (1 if inv.invoice_date.month >= 4 else 0)
    if data.note_date > date(fy_end_year, 11, 30) and (cgst or sgst or igst):
        raise_exception(db, scope.tenant_id, scope.company_id, "CREDIT_NOTE_GST_TIME_LIMIT",
                        f"Credit note on {inv.invoice_number} is after 30 Nov following the invoice FY; GST reduction may not be allowed. CA review required.",
                        severity="HIGH", owner_role="CA", entity_type="credit_note", entity_id=note.id)
    audit(db, scope, "CREDIT_NOTE_DRAFTED", "credit_note", note.id, {"invoice": inv.invoice_number, "total": note.total})
    return note


def issue_credit_note(db, scope, note: CreditNote):
    if note.status != "PENDING_APPROVAL":
        raise HTTPException(status_code=409, detail=f"Credit note is {note.status}")
    inv = db.query(TaxInvoice).filter(TaxInvoice.id == note.tax_invoice_id).with_for_update().one()
    check_approval(db, scope, "CREDIT_NOTE", _to_base(inv, note.total), note.created_by)
    ensure_period_open(db, scope, note.note_date)
    ar = db.query(ARInvoice).filter(ARInvoice.id == inv.ar_invoice_id).with_for_update().one()
    note.note_number = next_number(db, scope, "CREDIT_NOTE", note.note_date)

    # Revenue reversal spread across the invoice's revenue lines.
    lines, allocated = [], ZERO
    inv_lines = list(inv.lines)
    for idx, l in enumerate(inv_lines):
        if idx == len(inv_lines) - 1:
            part = note.taxable_value - allocated
        else:
            part = money(note.taxable_value * l.taxable_value / inv.taxable_total)
        allocated += part
        if part:
            lines.append(Line(account_id=l.revenue_account_id, debit=_to_base(inv, part), cost_centre=l.cost_centre,
                              memo=f"CN {note.note_number} on {inv.invoice_number}"))
    for role, amt in (("OUTPUT_CGST", note.cgst), ("OUTPUT_SGST", note.sgst), ("OUTPUT_IGST", note.igst)):
        if amt:
            lines.append(Line(account_id=account_by_role(db, scope, role).id, debit=_to_base(inv, amt)))
    debit_base = sum((ln.debit for ln in lines), ZERO)
    against_open = min(Decimal(ar.outstanding_amount), note.total)
    against_base = min(_to_base(inv, against_open), debit_base)
    excess_base = debit_base - against_base
    party = party_ledger_name(db, scope, "CLIENT", inv.client_id)
    if against_base:
        lines.append(Line(account_id=account_by_role(db, scope, "RECEIVABLE").id, credit=against_base, party_type="CLIENT",
                          party_id=inv.client_id, party_ledger_name=party, bill_reference=inv.invoice_number, bill_type="AGAINST"))
    if excess_base:
        # Invoice already settled: the credit becomes a customer credit (refund/adjust later).
        lines.append(Line(account_id=account_by_role(db, scope, "CUSTOMER_ADVANCE").id, credit=excess_base, party_type="CLIENT",
                          party_id=inv.client_id, party_ledger_name=party, bill_reference=note.note_number, bill_type="ADVANCE"))
    entry = build_journal(db, scope, entry_date=note.note_date, lines=lines, voucher_type="Credit Note",
                          source_type="CREDIT_NOTE", source_id=note.id, source_reference=note.note_number,
                          idempotency_key=f"CREDIT_NOTE:{note.id}", narration=f"Credit note {note.note_number} against {inv.invoice_number}: {note.reason}",
                          currency=inv.currency, exchange_rate=inv.exchange_rate, status="APPROVED", approved_by=scope.actor)
    ar.outstanding_amount = Decimal(ar.outstanding_amount) - against_open
    ar.invoice_amount = Decimal(ar.invoice_amount) - note.total
    if ar.outstanding_amount <= 0:
        ar.status = "PAID"
    inv.credited_taxable = Decimal(inv.credited_taxable) + note.taxable_value
    note.status, note.approved_by, note.approved_at, note.journal_id = "ISSUED", scope.actor, now(), entry.id
    audit(db, scope, "CREDIT_NOTE_ISSUED", "credit_note", note.id, {"number": note.note_number, "journal_id": entry.id})
