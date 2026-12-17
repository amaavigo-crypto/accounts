import calendar
from datetime import date, datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.audit import audit, raise_exception
from app.core.deps import Scope, get_scope, require_roles
from app.database import get_db
from app.modules.compliance import defaults
from app.modules.compliance.models import ComplianceObligation, ComplianceTask
from app.modules.foundation.services import get_company

router = APIRouter(prefix="/api/compliance", tags=["Compliance Calendar"])
REMINDER_STAGES = [30, 15, 7, 3, 1, 0]


def _clamp(y, m, d):
    return date(y, m, min(d, calendar.monthrange(y, m)[1]))


def due_dates(schedule: dict, start: date, end: date):
    """Yields (period_label, due_date) between start and end."""
    if schedule["type"] == "MONTHLY":
        y, m = start.year, start.month
        while True:
            pm = m - schedule.get("offset_months", 0)
            py = y + (pm - 1) // 12
            pm = (pm - 1) % 12 + 1
            due = _clamp(y, m, schedule["day"])
            if due > end:
                break
            if due >= start:
                yield f"{py}-{pm:02d}", due
            m += 1
            if m > 12:
                y, m = y + 1, 1
    elif schedule["type"] == "FIXED":
        for y in range(start.year, end.year + 1):
            for mm, dd in schedule["dates"]:
                due = _clamp(y, mm, dd)
                if start <= due <= end:
                    yield f"due-{due.isoformat()}", due
    else:
        raise HTTPException(status_code=422, detail="Unknown schedule type")


def ser_o(o):
    return {f: getattr(o, f) for f in ["id", "code", "name", "authority", "schedule", "owner_role", "requires_payment",
                                        "source_url", "notes", "applicable", "confirmed_by", "confirmed_at"]}


def ser_t(t, o=None):
    out = {f: getattr(t, f) for f in ["id", "obligation_id", "period_label", "original_due_date", "due_date", "extension_reference",
                                       "status", "filing_reference", "payment_reference", "evidence_note", "closed_by", "closed_at"]}
    if o:
        out.update(obligation_code=o.code, obligation_name=o.name, owner_role=o.owner_role, requires_payment=o.requires_payment)
    out["days_left"] = (t.due_date - date.today()).days
    return out


@router.post("/obligations/load-baseline")
def load_baseline(scope: Scope = Depends(require_roles("ADMIN", "CA")), db: Session = Depends(get_db)):
    company = get_company(db, scope)
    rows = defaults.COMMON + (defaults.LLP if company.entity_type == "LLP" else defaults.PVT_LTD if company.entity_type == "PVT_LTD" else [])
    have = {o.code for o in db.query(ComplianceObligation).filter(ComplianceObligation.company_id == scope.company_id)}
    n = 0
    for code, name, auth, sched, pay, url in rows:
        if code in have:
            continue
        db.add(ComplianceObligation(tenant_id=scope.tenant_id, company_id=scope.company_id, code=code, name=name, authority=auth,
                                    schedule=sched, requires_payment=pay, source_url=url, applicable=False,
                                    owner_role="ACCOUNTS", notes="Baseline only. CA/CS must confirm applicability and dates."))
        n += 1
    audit(db, scope, "COMPLIANCE_BASELINE_LOADED", "company", scope.company_id, {"added": n})
    db.commit()
    return {"added": n, "note": "All obligations are inactive until a CA confirms them."}


class ObligationIn(BaseModel):
    code: str = Field(min_length=2, max_length=40)
    name: str
    authority: Optional[str] = None
    schedule: dict
    owner_role: str = "ACCOUNTS"
    requires_payment: bool = False
    source_url: Optional[str] = None
    notes: Optional[str] = None


@router.post("/obligations", status_code=201)
def create_obligation(data: ObligationIn, scope: Scope = Depends(require_roles("ADMIN", "CA")), db: Session = Depends(get_db)):
    list(due_dates(data.schedule, date.today(), date.today() + timedelta(days=400)))  # validates schedule
    o = ComplianceObligation(tenant_id=scope.tenant_id, company_id=scope.company_id, applicable=False, **data.model_dump())
    db.add(o)
    db.flush()
    audit(db, scope, "OBLIGATION_CREATED", "compliance_obligation", o.id, data.model_dump())
    db.commit()
    return ser_o(o)


@router.get("/obligations")
def list_obligations(scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    return [ser_o(o) for o in db.query(ComplianceObligation).filter(ComplianceObligation.company_id == scope.company_id).order_by(ComplianceObligation.code)]


class ConfirmIn(BaseModel):
    applicable: bool
    schedule: Optional[dict] = None
    owner_role: Optional[str] = None
    notes: Optional[str] = None


@router.post("/obligations/{obligation_id}/confirm")
def confirm(obligation_id: int, data: ConfirmIn, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    if "CA" not in scope.roles:
        raise HTTPException(status_code=403, detail="Only the CA/CS confirms statutory applicability")
    o = db.query(ComplianceObligation).filter(ComplianceObligation.id == obligation_id, ComplianceObligation.company_id == scope.company_id).first()
    if not o:
        raise HTTPException(status_code=404, detail="Obligation not found")
    if data.schedule:
        list(due_dates(data.schedule, date.today(), date.today() + timedelta(days=400)))
        o.schedule = data.schedule
    if data.owner_role:
        o.owner_role = data.owner_role
    if data.notes:
        o.notes = data.notes
    o.applicable, o.confirmed_by, o.confirmed_at = data.applicable, scope.actor, datetime.utcnow()
    audit(db, scope, "OBLIGATION_CONFIRMED", "compliance_obligation", o.id, data.model_dump())
    db.commit()
    return ser_o(o)


def generate_tasks(db: Session, tenant_id: int, company_id: int, months_ahead: int = 3) -> int:
    start = date.today() - timedelta(days=31)
    end = date.today() + timedelta(days=31 * months_ahead)
    n = 0
    for o in db.query(ComplianceObligation).filter(ComplianceObligation.company_id == company_id, ComplianceObligation.applicable.is_(True)):
        have = {t.original_due_date for t in db.query(ComplianceTask).filter(ComplianceTask.obligation_id == o.id)}
        for label, due in due_dates(o.schedule, start, end):
            if due in have:
                continue
            db.add(ComplianceTask(tenant_id=tenant_id, company_id=company_id, obligation_id=o.id, period_label=label,
                                  original_due_date=due, due_date=due))
            n += 1
    return n


@router.post("/tasks/generate")
def generate(months_ahead: int = 3, scope: Scope = Depends(require_roles("ACCOUNTS", "CA", "ADMIN")), db: Session = Depends(get_db)):
    n = generate_tasks(db, scope.tenant_id, scope.company_id, months_ahead)
    db.commit()
    return {"created": n}


def linked_filing(db: Session, company_id: int, t: ComplianceTask, o: ComplianceObligation) -> dict | None:
    """What the books already know about this obligation: TDS returns and challans, GST payments, GSTR-2B uploads, salary dues paid.
    Read-only. {"source", "status", "detail", "filing_reference", "payment_reference"}; references only when there is real evidence."""
    from app.modules.gstr2b.models import Gstr2bImport
    from app.modules.ledger.models import JournalEntry
    from app.modules.tds.models import TdsChallan, TdsReturn
    d = t.original_due_date
    if o.code == "TDS_RETURN_Q":
        q, fy_year = {7: ("Q1", d.year), 10: ("Q2", d.year), 1: ("Q3", d.year - 1), 5: ("Q4", d.year - 1)}.get(d.month, (None, None))
        if not q:
            return None
        fy = f"{fy_year}-{(fy_year + 1) % 100:02d}"
        r = db.query(TdsReturn).filter(TdsReturn.company_id == company_id, TdsReturn.fy_code == fy, TdsReturn.quarter == q, TdsReturn.form == "26Q").first()
        if not r:
            return {"source": "TDS returns", "status": "NOT_PREPARED", "detail": f"No 26Q record for {fy} {q}", "filing_reference": None, "payment_reference": None}
        return {"source": "TDS returns", "status": r.status, "detail": f"26Q {fy} {q}: deducted {r.deducted_total}, deposited {r.deposited_total}",
                "filing_reference": r.token_number if r.status == "FILED" else None, "payment_reference": None}
    if o.code == "TDS_DEPOSIT":
        start = date(d.year, d.month, 1)
        ch = db.query(TdsChallan).filter(TdsChallan.company_id == company_id, TdsChallan.deposit_date >= start,
                                         TdsChallan.deposit_date <= t.due_date).all()
        if not ch:
            return {"source": "TDS challans", "status": "NO_CHALLAN", "detail": "No challan recorded in the deposit window", "filing_reference": None, "payment_reference": None}
        total = sum((c.tax_amount for c in ch), 0)
        unposted = [c for c in ch if not c.journal_id]
        return {"source": "TDS challans", "status": "CHALLAN_FOUND",
                "detail": f"{len(ch)} challan(s), total {total}" + (f"; {len(unposted)} not posted to the books" if unposted else ""),
                "filing_reference": None, "payment_reference": ", ".join(f"{c.bsr_code}/{c.challan_serial}" for c in ch)[:100]}
    if o.code in ("GSTR3B_M", "GSTR3B_Q", "GSTR1_M"):
        m = d.month - 1 or 12
        y = d.year - (1 if d.month == 1 else 0)
        period = f"{y}-{m:02d}"
        out = {"source": "GST", "status": "NOTHING_YET", "detail": "", "filing_reference": None, "payment_reference": None}
        imp = db.query(Gstr2bImport).filter(Gstr2bImport.company_id == company_id, Gstr2bImport.period == period, Gstr2bImport.status == "ACTIVE").first()
        pay = db.query(JournalEntry).filter(JournalEntry.company_id == company_id, JournalEntry.source_type == "GST_PAYMENT",
                                            JournalEntry.idempotency_key.like(f"GST_PAYMENT:{period}:%"),
                                            JournalEntry.status.in_(["PENDING_APPROVAL", "APPROVED"])).first()
        bits = []
        if imp:
            bits.append(f"GSTR-2B for {period} uploaded")
            out["status"] = "2B_UPLOADED"
        if pay and o.code != "GSTR1_M":
            bits.append(f"GST payment booked ({pay.source_reference}, {pay.status})")
            out["status"] = "PAYMENT_BOOKED" if pay.status == "APPROVED" else "PAYMENT_PENDING"
            if pay.status == "APPROVED":
                out["payment_reference"] = (pay.source_reference or "")[:100]
        out["detail"] = "; ".join(bits) or f"No GSTR-2B upload or GST payment for {period}"
        return out
    if o.code in ("EPF", "ESI"):
        head = "PF" if o.code == "EPF" else "ESI"
        start = date(d.year, d.month, 1)
        pay = db.query(JournalEntry).filter(JournalEntry.company_id == company_id, JournalEntry.source_type == "STATUTORY_PAYMENT",
                                            JournalEntry.idempotency_key.like(f"STATUTORY_PAYMENT:{head}:%"),
                                            JournalEntry.entry_date >= start, JournalEntry.entry_date <= t.due_date,
                                            JournalEntry.status == "APPROVED").first()
        if not pay:
            return {"source": "Payroll dues", "status": "NO_PAYMENT", "detail": f"No {head} payment booked in the window", "filing_reference": None, "payment_reference": None}
        return {"source": "Payroll dues", "status": "PAYMENT_BOOKED", "detail": f"{head} payment {pay.source_reference} on {pay.entry_date}, {pay.total_amount}",
                "filing_reference": None, "payment_reference": (pay.source_reference or "")[:100]}
    return None


@router.post("/tasks/{task_id}/use-linked")
def use_linked(task_id: int, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    """Copies the filing token / challan reference found in the books into the task's empty evidence fields.
    It never changes the status: a person still files or closes the task."""
    row = db.query(ComplianceTask, ComplianceObligation).join(ComplianceObligation).filter(
        ComplianceTask.id == task_id, ComplianceTask.company_id == scope.company_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Task not found")
    t, o = row
    scope.require(o.owner_role, "CA", "FINANCE_REVIEWER")
    if t.status == "CLOSED":
        raise HTTPException(status_code=409, detail="Task is closed")
    link = linked_filing(db, scope.company_id, t, o)
    if not link or not (link["filing_reference"] or link["payment_reference"]):
        raise HTTPException(status_code=409, detail="The books hold no filing or payment reference for this task yet")
    if link["filing_reference"] and not t.filing_reference:
        t.filing_reference = link["filing_reference"]
    if link["payment_reference"] and not t.payment_reference:
        t.payment_reference = link["payment_reference"]
    note = f"Evidence from {link['source']}: {link['detail']}"
    t.evidence_note = f"{t.evidence_note}\n{note}" if t.evidence_note else note
    audit(db, scope, "COMPLIANCE_EVIDENCE_LINKED", "compliance_task", t.id, link)
    db.commit()
    return {**ser_t(t, o), "linked": link}


@router.get("/tasks")
def tasks(status: Optional[str] = None, upcoming_days: Optional[int] = None, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    q = db.query(ComplianceTask, ComplianceObligation).join(ComplianceObligation).filter(ComplianceTask.company_id == scope.company_id)
    if status:
        q = q.filter(ComplianceTask.status == status)
    if upcoming_days is not None:
        q = q.filter(ComplianceTask.due_date <= date.today() + timedelta(days=upcoming_days), ComplianceTask.status != "CLOSED")
    return [{**ser_t(t, o), "linked": linked_filing(db, scope.company_id, t, o) if t.status != "CLOSED" else None} for t, o in q.order_by(ComplianceTask.due_date)]


class TaskUpdate(BaseModel):
    status: Optional[str] = None
    filing_reference: Optional[str] = None
    payment_reference: Optional[str] = None
    evidence_note: Optional[str] = None
    revised_due_date: Optional[date] = None
    extension_reference: Optional[str] = None


@router.patch("/tasks/{task_id}")
def update_task(task_id: int, data: TaskUpdate, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    row = db.query(ComplianceTask, ComplianceObligation).join(ComplianceObligation).filter(
        ComplianceTask.id == task_id, ComplianceTask.company_id == scope.company_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Task not found")
    t, o = row
    scope.require(o.owner_role, "CA", "FINANCE_REVIEWER")
    if t.status == "CLOSED":
        raise HTTPException(status_code=409, detail="Task is closed")
    if data.revised_due_date:
        if not data.extension_reference:
            raise HTTPException(status_code=422, detail="A notified extension reference is required to revise a due date")
        if "CA" not in scope.roles:
            raise HTTPException(status_code=403, detail="Only the CA can record an extension")
        t.due_date, t.extension_reference = data.revised_due_date, data.extension_reference
    for f in ("filing_reference", "payment_reference", "evidence_note"):
        if getattr(data, f) is not None:
            setattr(t, f, getattr(data, f))
    if data.status:
        allowed = {"NOT_STARTED", "PREPARATION", "REVIEW", "FILED", "PAID", "CLOSED"}
        if data.status not in allowed:
            raise HTTPException(status_code=422, detail="Invalid status")
        if data.status in {"FILED", "CLOSED"} and not t.filing_reference and not (o.requires_payment and t.payment_reference):
            raise HTTPException(status_code=422, detail="Filing evidence (ARN/SRN/acknowledgement) is required. A reminder or a prepared return is not compliance.")
        if data.status == "CLOSED" and o.requires_payment and not t.payment_reference:
            raise HTTPException(status_code=422, detail="Payment evidence (challan/CIN) is required to close this obligation")
        t.status = data.status
        if data.status == "CLOSED":
            t.closed_by, t.closed_at = scope.actor, datetime.utcnow()
    audit(db, scope, "COMPLIANCE_TASK_UPDATED", "compliance_task", t.id, data.model_dump(exclude_none=True))
    db.commit()
    return ser_t(t, o)


def run_reminders(db: Session) -> int:
    """30/15/7/3/1/0-day reminders and daily overdue escalation as finance exceptions."""
    today = date.today()
    n = 0
    rows = db.query(ComplianceTask, ComplianceObligation).join(ComplianceObligation).filter(ComplianceTask.status != "CLOSED").all()
    for t, o in rows:
        days = (t.due_date - today).days
        if days < 0:
            raise_exception(db, t.tenant_id, t.company_id, "COMPLIANCE_OVERDUE", f"{o.name} ({t.period_label}) was due {t.due_date} and is not closed",
                            severity="CRITICAL", owner_role=o.owner_role, entity_type="compliance_task", entity_id=t.id)
            n += 1
            continue
        stage = next((s for s in REMINDER_STAGES if days <= s), None)
        if stage is not None and (t.last_reminder_stage is None or stage < t.last_reminder_stage):
            t.last_reminder_stage = stage
            sev = "HIGH" if stage <= 3 else "MEDIUM" if stage <= 7 else "LOW"
            raise_exception(db, t.tenant_id, t.company_id, f"COMPLIANCE_DUE_{stage}D", f"{o.name} ({t.period_label}) due {t.due_date} ({days} days)",
                            severity=sev, owner_role=o.owner_role, entity_type="compliance_task", entity_id=t.id)
            n += 1
    return n
