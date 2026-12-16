import calendar
from datetime import date
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, selectinload

from app.core.audit import audit, raise_exception
from app.core.deps import Scope, get_scope, require_roles
from app.core.money import ZERO, money
from app.database import get_db
from app.modules.client_management.models import Client
from app.modules.foundation.models import ServiceItem
from app.modules.foundation.services import check_maker, next_number, now
from app.modules.revenue_ops.models import Contract, ContractMilestone, RecurringPlan
from app.modules.tax_invoices.schemas import LineIn, TaxInvoiceCreate
from app.modules.tax_invoices.services import build_draft

contracts = APIRouter(prefix="/api/contracts", tags=["Contracts & Orders"])
recurring = APIRouter(prefix="/api/recurring", tags=["Recurring billing"])
PREPARERS = ("ACCOUNTS", "SALES", "FINANCE_REVIEWER")
FREQ_MONTHS = {"MONTHLY": 1, "QUARTERLY": 3, "HALF_YEARLY": 6, "YEARLY": 12}


# ---------------- helpers ----------------

def add_months(d: date, months: int, day: int | None = None) -> date:
    y, m = divmod(d.year * 12 + d.month - 1 + months, 12)
    m += 1
    want = day if day is not None else d.day
    return date(y, m, min(want, calendar.monthrange(y, m)[1]))


def first_run(start: date, dom: int) -> date:
    cand = add_months(start, 0, dom)
    return cand if cand >= start else add_months(start, 1, dom)


def _client(db, scope, client_id) -> Client:
    c = db.query(Client).filter(Client.id == client_id, Client.company_id == scope.company_id).first()
    if not c:
        raise HTTPException(status_code=404, detail="Client not found in this company")
    return c


def _service(db, scope, service_id) -> ServiceItem:
    s = db.query(ServiceItem).filter(ServiceItem.id == service_id, ServiceItem.company_id == scope.company_id,
                                     ServiceItem.is_active.is_(True)).first()
    if not s:
        raise HTTPException(status_code=422, detail=f"Service {service_id} not found or inactive")
    return s


# ---------------- contracts ----------------

class MilestoneIn(BaseModel):
    description: str = Field(min_length=1, max_length=300)
    service_item_id: int
    quantity: Decimal = Field(default=Decimal("1"), gt=0)
    unit_price: Decimal = Field(ge=0)
    bill_on: date


class ContractIn(BaseModel):
    client_id: int
    kind: str = Field(default="CONTRACT", pattern="^(CONTRACT|ORDER)$")
    title: str = Field(min_length=2, max_length=200)
    start_date: date
    end_date: Optional[date] = None
    currency: str = Field(default="INR", min_length=3, max_length=3)
    value_cap: Optional[Decimal] = Field(default=None, gt=0)
    po_reference: Optional[str] = None
    notes: Optional[str] = None
    milestones: list[MilestoneIn] = Field(min_length=1)


class BillIn(BaseModel):
    invoice_date: Optional[date] = None
    exchange_rate: Optional[Decimal] = Field(default=None, gt=0)


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3)


def _val(m: ContractMilestone) -> Decimal:
    return money(Decimal(m.quantity) * Decimal(m.unit_price))


def ser_contract(c: Contract) -> dict:
    live = [m for m in c.milestones if m.status != "CANCELLED"]
    planned = [m for m in live if m.status == "PLANNED"]
    billed_value = sum((_val(m) for m in live if m.status == "BILLED"), ZERO)
    planned_value = sum((_val(m) for m in planned), ZERO)
    out = {f: getattr(c, f) for f in ["id", "client_id", "kind", "contract_no", "title", "start_date", "end_date", "currency",
                                       "value_cap", "po_reference", "notes", "status", "created_by", "created_at",
                                       "activated_by", "activated_at", "terminated_reason"]}
    out.update(billed_value=billed_value, planned_value=planned_value, schedule_value=billed_value + planned_value,
               cap_remaining=(Decimal(c.value_cap) - billed_value - planned_value) if c.value_cap else None,
               next_bill_on=min((m.bill_on for m in planned), default=None),
               days_to_end=(c.end_date - date.today()).days if c.end_date and c.status == "ACTIVE" else None)
    out["milestones"] = [{f: getattr(m, f) for f in ["id", "seq", "description", "service_item_id", "quantity", "unit_price",
                                                       "bill_on", "status", "tax_invoice_id"]} | {"value": _val(m)}
                         for m in c.milestones]
    return out


def _get_contract(db, scope, cid, lock=False) -> Contract:
    q = db.query(Contract).options(selectinload(Contract.milestones)).filter(Contract.id == cid, Contract.company_id == scope.company_id)
    if lock:
        q = q.with_for_update()
    c = q.first()
    if not c:
        raise HTTPException(status_code=404, detail="Contract not found")
    return c


def _check_schedule(c: Contract, extra=ZERO):
    if c.value_cap:
        total = sum((_val(m) for m in c.milestones if m.status != "CANCELLED"), ZERO) + extra
        if total > Decimal(c.value_cap):
            raise HTTPException(status_code=422, detail=f"Billing schedule ({total}) exceeds the contract value cap ({c.value_cap})")


@contracts.post("", status_code=201)
def create_contract(data: ContractIn, scope: Scope = Depends(require_roles(*PREPARERS)), db: Session = Depends(get_db)):
    _client(db, scope, data.client_id)
    if data.end_date and data.end_date < data.start_date:
        raise HTTPException(status_code=422, detail="End date is before start date")
    c = Contract(tenant_id=scope.tenant_id, company_id=scope.company_id, client_id=data.client_id, kind=data.kind,
                 contract_no="PENDING", title=data.title, start_date=data.start_date, end_date=data.end_date,
                 currency=data.currency.upper(), value_cap=data.value_cap, po_reference=data.po_reference, notes=data.notes,
                 created_by=scope.actor)
    for i, m in enumerate(data.milestones, start=1):
        _service(db, scope, m.service_item_id)
        if m.bill_on < data.start_date or (data.end_date and m.bill_on > data.end_date):
            raise HTTPException(status_code=422, detail=f"Milestone {i} billing date is outside the contract period")
        c.milestones.append(ContractMilestone(seq=i, description=m.description, service_item_id=m.service_item_id,
                                              quantity=m.quantity, unit_price=m.unit_price, bill_on=m.bill_on))
    _check_schedule(c)
    c.contract_no = next_number(db, scope, "CONTRACT" if data.kind == "CONTRACT" else "ORDER", data.start_date)
    db.add(c)
    db.flush()
    audit(db, scope, "CONTRACT_CREATED", "contract", c.id, {"no": c.contract_no, "kind": c.kind})
    db.commit()
    return ser_contract(_get_contract(db, scope, c.id))


@contracts.get("")
def list_contracts(status: Optional[str] = None, client_id: Optional[int] = None, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    q = db.query(Contract).options(selectinload(Contract.milestones)).filter(Contract.company_id == scope.company_id)
    if status:
        q = q.filter(Contract.status == status)
    if client_id:
        q = q.filter(Contract.client_id == client_id)
    return [ser_contract(c) for c in q.order_by(Contract.id.desc()).limit(500)]


@contracts.get("/{contract_id}")
def get_contract(contract_id: int, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    return ser_contract(_get_contract(db, scope, contract_id))


@contracts.post("/{contract_id}/activate")
def activate(contract_id: int, scope: Scope = Depends(require_roles("APPROVER", "FINANCE_REVIEWER")), db: Session = Depends(get_db)):
    c = _get_contract(db, scope, contract_id, lock=True)
    if c.status != "DRAFT":
        raise HTTPException(status_code=409, detail=f"Contract is {c.status}")
    check_maker(db, scope, c.created_by, "CONTRACT", "Maker-checker: you cannot activate a contract you created", {"contract": c.contract_no})
    c.status, c.activated_by, c.activated_at = "ACTIVE", scope.actor, now()
    audit(db, scope, "CONTRACT_ACTIVATED", "contract", c.id)
    db.commit()
    return ser_contract(c)


@contracts.post("/{contract_id}/terminate")
def terminate(contract_id: int, data: ReasonIn, scope: Scope = Depends(require_roles("APPROVER", "FINANCE_REVIEWER")), db: Session = Depends(get_db)):
    c = _get_contract(db, scope, contract_id, lock=True)
    if c.status not in ("DRAFT", "ACTIVE"):
        raise HTTPException(status_code=409, detail=f"Contract is {c.status}")
    for m in c.milestones:
        if m.status == "PLANNED":
            m.status = "CANCELLED"
    c.status, c.terminated_reason = "TERMINATED", data.reason
    audit(db, scope, "CONTRACT_TERMINATED", "contract", c.id, {"reason": data.reason})
    db.commit()
    return ser_contract(c)


@contracts.post("/{contract_id}/milestones", status_code=201)
def add_milestone(contract_id: int, data: MilestoneIn, scope: Scope = Depends(require_roles(*PREPARERS)), db: Session = Depends(get_db)):
    c = _get_contract(db, scope, contract_id, lock=True)
    if c.status not in ("DRAFT", "ACTIVE"):
        raise HTTPException(status_code=409, detail=f"Contract is {c.status}")
    _service(db, scope, data.service_item_id)
    if data.bill_on < c.start_date or (c.end_date and data.bill_on > c.end_date):
        raise HTTPException(status_code=422, detail="Billing date is outside the contract period")
    _check_schedule(c, money(data.quantity * data.unit_price))
    c.milestones.append(ContractMilestone(seq=len(c.milestones) + 1, description=data.description, service_item_id=data.service_item_id,
                                          quantity=data.quantity, unit_price=data.unit_price, bill_on=data.bill_on))
    audit(db, scope, "CONTRACT_MILESTONE_ADDED", "contract", c.id)
    db.commit()
    return ser_contract(_get_contract(db, scope, c.id))


@contracts.post("/{contract_id}/milestones/{milestone_id}/cancel")
def cancel_milestone(contract_id: int, milestone_id: int, scope: Scope = Depends(require_roles(*PREPARERS)), db: Session = Depends(get_db)):
    c = _get_contract(db, scope, contract_id, lock=True)
    m = next((x for x in c.milestones if x.id == milestone_id), None)
    if not m or m.status != "PLANNED":
        raise HTTPException(status_code=404, detail="Planned milestone not found")
    m.status = "CANCELLED"
    _roll_status(c)
    audit(db, scope, "CONTRACT_MILESTONE_CANCELLED", "contract", c.id, {"milestone": m.id})
    db.commit()
    return ser_contract(c)


def _roll_status(c: Contract):
    if c.status == "ACTIVE" and not any(m.status == "PLANNED" for m in c.milestones) and any(m.status == "BILLED" for m in c.milestones):
        c.status = "COMPLETED"


@contracts.post("/{contract_id}/milestones/{milestone_id}/bill")
def bill_milestone(contract_id: int, milestone_id: int, data: BillIn, scope: Scope = Depends(require_roles(*PREPARERS)), db: Session = Depends(get_db)):
    """Creates the DRAFT tax invoice for a milestone. Same milestone -> same invoice (idempotent)."""
    c = _get_contract(db, scope, contract_id, lock=True)
    if c.status != "ACTIVE":
        raise HTTPException(status_code=409, detail="Only ACTIVE contracts can be billed (activation needs a second person)")
    m = next((x for x in c.milestones if x.id == milestone_id), None)
    if not m or m.status == "CANCELLED":
        raise HTTPException(status_code=404, detail="Milestone not found")
    inv_date = data.invoice_date or date.today()
    rate = data.exchange_rate or Decimal("1")
    if c.currency != "INR" and not data.exchange_rate:
        from app.modules.forex.services import rate_on
        rate = rate_on(db, scope.company_id, c.currency, inv_date)
        if rate is None:
            raise HTTPException(status_code=422, detail=f"Enter an exchange rate for {c.currency} (none stored for {inv_date})")
    body = TaxInvoiceCreate(
        client_id=c.client_id, billing_event_key=f"CTR-{c.id}-M{m.id}", invoice_date=inv_date, currency=c.currency,
        exchange_rate=rate, po_reference=c.po_reference, notes=f"{c.contract_no} - {m.description}",
        lines=[LineIn(service_item_id=m.service_item_id, description=m.description, quantity=m.quantity, unit_price=m.unit_price)])
    inv = build_draft(db, scope, body)
    m.status, m.tax_invoice_id = "BILLED", inv.id
    _roll_status(c)
    audit(db, scope, "CONTRACT_MILESTONE_BILLED", "contract", c.id, {"milestone": m.id, "tax_invoice_id": inv.id})
    db.commit()
    return {"tax_invoice_id": inv.id, "contract": ser_contract(_get_contract(db, scope, c.id))}


# ---------------- recurring billing ----------------

class PlanLine(BaseModel):
    service_item_id: int
    description: Optional[str] = None
    quantity: Decimal = Field(default=Decimal("1"), gt=0)
    unit_price: Decimal = Field(ge=0)
    discount: Decimal = Field(default=Decimal("0"), ge=0)


class PlanIn(BaseModel):
    client_id: int
    contract_id: Optional[int] = None
    name: str = Field(min_length=2, max_length=200)
    frequency: str = Field(pattern="^(MONTHLY|QUARTERLY|HALF_YEARLY|YEARLY)$")
    day_of_month: int = Field(default=1, ge=1, le=28)
    start_date: date
    end_date: Optional[date] = None
    currency: str = Field(default="INR", min_length=3, max_length=3)
    po_reference: Optional[str] = None
    lines: list[PlanLine] = Field(min_length=1)


def ser_plan(p: RecurringPlan) -> dict:
    return {f: getattr(p, f) for f in ["id", "client_id", "contract_id", "name", "frequency", "day_of_month", "start_date", "end_date",
                                        "next_run_date", "currency", "lines", "po_reference", "status", "runs", "last_run_date",
                                        "last_error", "created_by", "created_at"]}


@recurring.post("", status_code=201)
def create_plan(data: PlanIn, scope: Scope = Depends(require_roles(*PREPARERS)), db: Session = Depends(get_db)):
    _client(db, scope, data.client_id)
    if data.contract_id:
        c = _get_contract(db, scope, data.contract_id)
        if c.client_id != data.client_id:
            raise HTTPException(status_code=422, detail="Contract belongs to a different client")
    for ln in data.lines:
        _service(db, scope, ln.service_item_id)
    if data.end_date and data.end_date < data.start_date:
        raise HTTPException(status_code=422, detail="End date is before start date")
    p = RecurringPlan(tenant_id=scope.tenant_id, company_id=scope.company_id, client_id=data.client_id, contract_id=data.contract_id,
                      name=data.name, frequency=data.frequency, day_of_month=data.day_of_month, start_date=data.start_date,
                      end_date=data.end_date, next_run_date=first_run(data.start_date, data.day_of_month),
                      currency=data.currency.upper(), po_reference=data.po_reference,
                      lines=[{**ln.model_dump(mode="json")} for ln in data.lines], created_by=scope.actor)
    db.add(p)
    db.flush()
    audit(db, scope, "RECURRING_PLAN_CREATED", "recurring_plan", p.id, {"name": p.name, "frequency": p.frequency})
    db.commit()
    return ser_plan(p)


@recurring.get("")
def list_plans(scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    return [ser_plan(p) for p in db.query(RecurringPlan).filter(RecurringPlan.company_id == scope.company_id).order_by(RecurringPlan.id.desc())]


def _set_status(db, scope, plan_id, allowed_from, to):
    p = db.query(RecurringPlan).filter(RecurringPlan.id == plan_id, RecurringPlan.company_id == scope.company_id).with_for_update().first()
    if not p:
        raise HTTPException(status_code=404, detail="Plan not found")
    if p.status not in allowed_from:
        raise HTTPException(status_code=409, detail=f"Plan is {p.status}")
    p.status = to
    audit(db, scope, f"RECURRING_PLAN_{to}", "recurring_plan", p.id)
    db.commit()
    return ser_plan(p)


@recurring.post("/{plan_id}/pause")
def pause(plan_id: int, scope: Scope = Depends(require_roles(*PREPARERS)), db: Session = Depends(get_db)):
    return _set_status(db, scope, plan_id, ("ACTIVE",), "PAUSED")


@recurring.post("/{plan_id}/resume")
def resume(plan_id: int, scope: Scope = Depends(require_roles(*PREPARERS)), db: Session = Depends(get_db)):
    return _set_status(db, scope, plan_id, ("PAUSED",), "ACTIVE")


@recurring.post("/{plan_id}/end")
def end(plan_id: int, scope: Scope = Depends(require_roles(*PREPARERS)), db: Session = Depends(get_db)):
    return _set_status(db, scope, plan_id, ("ACTIVE", "PAUSED"), "ENDED")


def run_due_for_company(db: Session, scope: Scope, as_of: date) -> list[dict]:
    """Creates DRAFT invoices for every due cycle (max 12 per plan per run). Safe to run repeatedly:
    each cycle has its own billing_event_key, so a cycle can never be billed twice."""
    from app.modules.forex.services import rate_on
    results = []
    plans = db.query(RecurringPlan).filter(RecurringPlan.company_id == scope.company_id, RecurringPlan.status == "ACTIVE",
                                           RecurringPlan.next_run_date <= as_of).with_for_update().all()
    for p in plans:
        for _ in range(12):
            if p.next_run_date > as_of:
                break
            if p.end_date and p.next_run_date > p.end_date:
                p.status = "ENDED"
                break
            run_date = p.next_run_date
            try:
                rate = Decimal("1")
                if p.currency != "INR":
                    rate = rate_on(db, p.company_id, p.currency, run_date)
                    if rate is None:
                        raise HTTPException(status_code=422, detail=f"No {p.currency} exchange rate stored for {run_date}")
                body = TaxInvoiceCreate(
                    client_id=p.client_id, billing_event_key=f"REC-{p.id}-{run_date.isoformat()}", invoice_date=run_date,
                    currency=p.currency, exchange_rate=rate, po_reference=p.po_reference, notes=f"{p.name} ({run_date:%b %Y})",
                    lines=[LineIn(**ln) for ln in p.lines])
                sp = db.begin_nested()
                try:
                    inv = build_draft(db, scope, body)
                    sp.commit()
                except Exception:
                    sp.rollback()
                    raise
            except HTTPException as e:
                p.last_error = f"{run_date}: {e.detail}"
                raise_exception(db, p.tenant_id, p.company_id, "RECURRING_BILLING_FAILED",
                                f"Recurring plan '{p.name}' could not create its invoice for {run_date}: {e.detail}",
                                severity="MEDIUM", owner_role="ACCOUNTS", entity_type="recurring_plan", entity_id=p.id)
                results.append({"plan_id": p.id, "run_date": run_date, "error": e.detail})
                break
            p.runs += 1
            p.last_run_date, p.last_error = run_date, None
            p.next_run_date = add_months(run_date, FREQ_MONTHS[p.frequency], p.day_of_month)
            results.append({"plan_id": p.id, "run_date": run_date, "tax_invoice_id": inv.id})
        if p.end_date and p.next_run_date > p.end_date and p.status == "ACTIVE":
            p.status = "ENDED"
    return results


@recurring.post("/run-due")
def run_due(as_of: Optional[date] = None, scope: Scope = Depends(require_roles("ACCOUNTS", "FINANCE_REVIEWER")), db: Session = Depends(get_db)):
    results = run_due_for_company(db, scope, as_of or date.today())
    audit(db, scope, "RECURRING_RUN", "recurring_plan", None, {"created": sum(1 for r in results if "tax_invoice_id" in r), "failed": sum(1 for r in results if "error" in r)})
    db.commit()
    return {"as_of": as_of or date.today(), "results": results}
