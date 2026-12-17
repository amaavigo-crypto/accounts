import re
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.deps import Scope, get_scope, require_roles
from app.core.models import ROLES
from app.database import get_db
from app.modules.foundation import defaults
from app.modules.foundation.models import (
    ACCOUNT_TYPES, OPTIONAL_ROLES, SYSTEM_ROLES, Account, ApprovalRule, FinancialPeriod,
    NumberSeries, ServiceItem, TaxRule,
)
from app.modules.foundation.schemas import (
    AccountCreate, AccountUpdate, ApprovalRuleCreate, CompanyUpdate,
    PeriodCreate, PeriodLock, SeriesUpdate, ServiceItemCreate,
    ServiceItemUpdate, TaxRuleCreate,
)
from app.modules.foundation.services import get_company, now, other_approvers, scoped_account

router = APIRouter(prefix="/api/foundation", tags=["Foundation"])

GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
PAN_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
TAN_RE = re.compile(r"^[A-Z]{4}[0-9]{5}[A-Z]$")


def _row(obj, fields):
    return {f: getattr(obj, f) for f in fields}


# ---------------- Company (FIN-001) ----------------

COMPANY_FIELDS = ["id", "tenant_id", "name", "code", "legal_name", "entity_type", "gstin", "pan", "tan",
                  "cin_llpin", "state_code", "registered_address", "city", "pincode", "base_currency", "einvoice_applicable",
                  "lut_number", "lut_valid_from", "lut_valid_to", "tally_company_name", "is_active", "solo_approval"]


@router.get("/company")
def get_company_profile(scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    return _row(get_company(db, scope), COMPANY_FIELDS)


@router.patch("/company")
def update_company(data: CompanyUpdate, scope: Scope = Depends(require_roles("ADMIN")), db: Session = Depends(get_db)):
    company = get_company(db, scope)
    changes = data.model_dump(exclude_unset=True)
    if "gstin" in changes and changes["gstin"]:
        changes["gstin"] = changes["gstin"].upper()
        if not GSTIN_RE.match(changes["gstin"]):
            raise HTTPException(status_code=422, detail="Invalid GSTIN format")
        state = changes.get("state_code") or company.state_code
        if state and changes["gstin"][:2] != state:
            raise HTTPException(status_code=422, detail="GSTIN state code does not match company state code")
    if changes.get("pan"):
        changes["pan"] = changes["pan"].upper()
        if not PAN_RE.match(changes["pan"]):
            raise HTTPException(status_code=422, detail="Invalid PAN format")
    if changes.get("tan"):
        changes["tan"] = changes["tan"].upper()
        if not TAN_RE.match(changes["tan"]):
            raise HTTPException(status_code=422, detail="Invalid TAN format")
    if changes.get("solo_approval") is None:
        changes.pop("solo_approval", None)
    if changes.get("solo_approval") and not company.solo_approval and other_approvers(db, scope):
        raise HTTPException(status_code=422, detail="Solo approval is only for companies with one approver. Other people here can already approve.")
    if changes.get("code"):
        changes["code"] = changes["code"].upper()
    before = _row(company, list(changes.keys()))
    for k, v in changes.items():
        setattr(company, k, v)
    audit(db, scope, "COMPANY_UPDATED", "company", company.id, {"before": before, "after": changes})
    db.commit()
    return _row(company, COMPANY_FIELDS)


@router.get("/readiness")
def readiness(scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    """What is still missing before transactions can be posted."""
    company = get_company(db, scope)
    missing = []
    for f in ["code", "legal_name", "entity_type", "gstin", "pan", "state_code", "tally_company_name"]:
        if not getattr(company, f):
            missing.append(f"company.{f}")
    roles_mapped = {a.system_role for a in db.query(Account).filter(Account.company_id == scope.company_id, Account.system_role.isnot(None))}
    missing += [f"account_role.{r}" for r in SYSTEM_ROLES if r not in OPTIONAL_ROLES and r not in roles_mapped]
    if not db.query(Account).filter(Account.company_id == scope.company_id, Account.is_bank.is_(True)).count():
        missing.append("bank_account")
    unmapped = db.query(Account).filter(Account.company_id == scope.company_id, Account.is_active.is_(True), Account.tally_ledger_name.is_(None)).count()
    if unmapped:
        missing.append(f"tally_ledger_name on {unmapped} account(s)")
    if not db.query(FinancialPeriod).filter(FinancialPeriod.company_id == scope.company_id).count():
        missing.append("financial_period")
    if not db.query(TaxRule).filter(TaxRule.company_id == scope.company_id, TaxRule.status == "APPROVED").count():
        missing.append("approved_tax_rules (CA sign-off)")
    if not db.query(ServiceItem).filter(ServiceItem.company_id == scope.company_id).count():
        missing.append("service_items")
    return {"ready": not missing, "missing": missing}


@router.post("/setup-defaults")
def setup_defaults(scope: Scope = Depends(require_roles("ADMIN")), db: Session = Depends(get_db)):
    """Creates the starter chart of accounts, current FY and DRAFT GST rules. Idempotent."""
    created = {"accounts": 0, "tax_rules": 0, "periods": 0}
    existing_codes = {a.code for a in db.query(Account).filter(Account.company_id == scope.company_id)}
    existing_roles = {a.system_role for a in db.query(Account).filter(Account.company_id == scope.company_id, Account.system_role.isnot(None))}
    for code, name, typ, group, role, is_bank in defaults.DEFAULT_ACCOUNTS:
        if code in existing_codes or (role and role in existing_roles):
            continue
        db.add(Account(tenant_id=scope.tenant_id, company_id=scope.company_id, code=code, name=name,
                       account_type=typ, group_name=group, system_role=role, is_bank=is_bank,
                       tally_ledger_name=name))
        created["accounts"] += 1
    existing_rules = {r.code for r in db.query(TaxRule).filter(TaxRule.company_id == scope.company_id)}
    for tax_type, code, desc, rate, threshold in defaults.DEFAULT_TAX_RULES:
        if code in existing_rules:
            continue
        db.add(TaxRule(tenant_id=scope.tenant_id, company_id=scope.company_id, tax_type=tax_type, code=code,
                       description=desc, rate=rate, threshold=threshold,
                       effective_from=defaults.DEFAULT_RULES_EFFECTIVE_FROM, status="DRAFT",
                       source_url="https://cbic-gst.gov.in", created_by=scope.actor))
        created["tax_rules"] += 1
    today = date.today()
    start_year = today.year if today.month >= 4 else today.year - 1
    if not db.query(FinancialPeriod).filter(FinancialPeriod.company_id == scope.company_id).count():
        db.add(_period(scope, start_year))
        created["periods"] += 1
    audit(db, scope, "DEFAULTS_CREATED", "company", scope.company_id, created)
    db.commit()
    return {"created": created, "note": "GST rules were created as DRAFT. A CA must approve them before invoicing."}


# ---------------- Periods ----------------

def _period(scope, start_year: int) -> FinancialPeriod:
    return FinancialPeriod(tenant_id=scope.tenant_id, company_id=scope.company_id,
                           fy_code=f"{start_year}-{str(start_year + 1)[-2:]}",
                           start_date=date(start_year, 4, 1), end_date=date(start_year + 1, 3, 31))


PERIOD_FIELDS = ["id", "fy_code", "start_date", "end_date", "locked_until", "status", "locked_by", "locked_at"]


@router.get("/periods")
def list_periods(scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    rows = db.query(FinancialPeriod).filter(FinancialPeriod.company_id == scope.company_id).order_by(FinancialPeriod.start_date)
    return [_row(p, PERIOD_FIELDS) for p in rows]


@router.post("/periods", status_code=201)
def create_period(data: PeriodCreate, scope: Scope = Depends(require_roles("ADMIN")), db: Session = Depends(get_db)):
    period = _period(scope, data.start_year)
    if db.query(FinancialPeriod).filter(FinancialPeriod.company_id == scope.company_id, FinancialPeriod.fy_code == period.fy_code).first():
        raise HTTPException(status_code=409, detail="Financial year already exists")
    db.add(period)
    audit(db, scope, "PERIOD_CREATED", "financial_period", period.fy_code)
    db.commit()
    return _row(period, PERIOD_FIELDS)


@router.post("/periods/{period_id}/lock")
def lock_period(period_id: int, data: PeriodLock, scope: Scope = Depends(require_roles("FINANCE_REVIEWER", "APPROVER")), db: Session = Depends(get_db)):
    period = db.query(FinancialPeriod).filter(FinancialPeriod.id == period_id, FinancialPeriod.company_id == scope.company_id).with_for_update().first()
    if not period:
        raise HTTPException(status_code=404, detail="Period not found")
    if not (period.start_date <= data.locked_until <= period.end_date):
        raise HTTPException(status_code=422, detail="Lock date must fall within the financial year")
    if period.locked_until and data.locked_until < period.locked_until:
        raise HTTPException(status_code=422, detail="Locks can only move forward. Reopening needs an ADMIN unlock.")
    period.locked_until = data.locked_until
    period.locked_by = scope.actor
    period.locked_at = now()
    if data.locked_until == period.end_date:
        period.status = "CLOSED"
    audit(db, scope, "PERIOD_LOCKED", "financial_period", period.id, {"locked_until": data.locked_until})
    db.commit()
    return _row(period, PERIOD_FIELDS)


@router.post("/periods/{period_id}/unlock")
def unlock_period(period_id: int, data: PeriodLock, scope: Scope = Depends(require_roles("ADMIN")), db: Session = Depends(get_db)):
    period = db.query(FinancialPeriod).filter(FinancialPeriod.id == period_id, FinancialPeriod.company_id == scope.company_id).with_for_update().first()
    if not period:
        raise HTTPException(status_code=404, detail="Period not found")
    before = period.locked_until
    period.locked_until = data.locked_until if data.locked_until >= period.start_date else None
    period.status = "OPEN"
    audit(db, scope, "PERIOD_UNLOCKED", "financial_period", period.id, {"before": before, "after": period.locked_until})
    db.commit()
    return _row(period, PERIOD_FIELDS)


# ---------------- Numbering ----------------

@router.get("/number-series")
def list_series(scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    rows = db.query(NumberSeries).filter(NumberSeries.company_id == scope.company_id).order_by(NumberSeries.doc_type)
    return [_row(s, ["id", "doc_type", "fy_code", "prefix", "next_number", "padding"]) for s in rows]


@router.patch("/number-series/{series_id}")
def update_series(series_id: int, data: SeriesUpdate, scope: Scope = Depends(require_roles("ADMIN")), db: Session = Depends(get_db)):
    s = db.query(NumberSeries).filter(NumberSeries.id == series_id, NumberSeries.company_id == scope.company_id).with_for_update().first()
    if not s:
        raise HTTPException(status_code=404, detail="Series not found")
    if s.next_number > 1:
        raise HTTPException(status_code=409, detail="Series already used in this FY; prefix cannot change")
    s.prefix, s.padding = data.prefix, data.padding
    audit(db, scope, "SERIES_UPDATED", "number_series", s.id, data.model_dump())
    db.commit()
    return {"id": s.id, "prefix": s.prefix}


# ---------------- Chart of accounts (FIN-002) ----------------

ACCOUNT_FIELDS = ["id", "code", "name", "account_type", "group_name", "system_role", "is_bank", "tally_ledger_name", "is_active"]


@router.get("/accounts")
def list_accounts(scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    rows = db.query(Account).filter(Account.company_id == scope.company_id).order_by(Account.code)
    return [_row(a, ACCOUNT_FIELDS) for a in rows]


@router.post("/accounts", status_code=201)
def create_account(data: AccountCreate, scope: Scope = Depends(require_roles("ADMIN", "FINANCE_REVIEWER")), db: Session = Depends(get_db)):
    if data.system_role:
        if data.system_role not in SYSTEM_ROLES:
            raise HTTPException(status_code=422, detail="Unknown system role")
        if SYSTEM_ROLES[data.system_role] != data.account_type:
            raise HTTPException(status_code=422, detail=f"{data.system_role} must be an {SYSTEM_ROLES[data.system_role]} account")
        if db.query(Account).filter(Account.company_id == scope.company_id, Account.system_role == data.system_role).first():
            raise HTTPException(status_code=409, detail="System role already mapped")
    if db.query(Account).filter(Account.company_id == scope.company_id, Account.code == data.code).first():
        raise HTTPException(status_code=409, detail="Account code already exists")
    if data.is_bank and data.account_type != "ASSET":
        raise HTTPException(status_code=422, detail="Bank accounts must be ASSET")
    acc = Account(tenant_id=scope.tenant_id, company_id=scope.company_id, **data.model_dump())
    db.add(acc)
    db.flush()
    audit(db, scope, "ACCOUNT_CREATED", "account", acc.id, data.model_dump())
    db.commit()
    return _row(acc, ACCOUNT_FIELDS)


@router.patch("/accounts/{account_id}")
def update_account(account_id: int, data: AccountUpdate, scope: Scope = Depends(require_roles("ADMIN", "FINANCE_REVIEWER")), db: Session = Depends(get_db)):
    acc = db.query(Account).filter(Account.id == account_id, Account.company_id == scope.company_id).first()
    if not acc:
        raise HTTPException(status_code=404, detail="Account not found")
    changes = data.model_dump(exclude_unset=True)
    if changes.get("is_active") is False and acc.system_role:
        raise HTTPException(status_code=409, detail="Remap the system role before deactivating this account")
    before = _row(acc, list(changes.keys()))
    for k, v in changes.items():
        setattr(acc, k, v)
    audit(db, scope, "ACCOUNT_UPDATED", "account", acc.id, {"before": before, "after": changes})
    db.commit()
    return _row(acc, ACCOUNT_FIELDS)


# ---------------- Tax rules ----------------

TAX_FIELDS = ["id", "tax_type", "code", "description", "rate", "threshold", "legal_reference", "source_url",
              "effective_from", "effective_to", "version", "status", "created_by", "approved_by", "approved_at"]


@router.get("/tax-rules")
def list_tax_rules(scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    rows = db.query(TaxRule).filter(TaxRule.company_id == scope.company_id).order_by(TaxRule.code, TaxRule.effective_from)
    return [_row(r, TAX_FIELDS) for r in rows]


@router.post("/tax-rules", status_code=201)
def create_tax_rule(data: TaxRuleCreate, scope: Scope = Depends(require_roles("CA", "FINANCE_REVIEWER")), db: Session = Depends(get_db)):
    if data.effective_to and data.effective_to < data.effective_from:
        raise HTTPException(status_code=422, detail="effective_to is before effective_from")
    latest = db.query(TaxRule).filter(TaxRule.company_id == scope.company_id, TaxRule.code == data.code).order_by(TaxRule.version.desc()).first()
    rule = TaxRule(tenant_id=scope.tenant_id, company_id=scope.company_id, **data.model_dump(),
                   version=(latest.version + 1) if latest else 1, status="DRAFT", created_by=scope.actor)
    db.add(rule)
    db.flush()
    audit(db, scope, "TAX_RULE_CREATED", "tax_rule", rule.id, data.model_dump())
    db.commit()
    return _row(rule, TAX_FIELDS)


@router.post("/tax-rules/{rule_id}/approve")
def approve_tax_rule(rule_id: int, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    if "CA" not in scope.roles:
        raise HTTPException(status_code=403, detail="Only a CA can approve tax rules")
    rule = db.query(TaxRule).filter(TaxRule.id == rule_id, TaxRule.company_id == scope.company_id).with_for_update().first()
    if not rule:
        raise HTTPException(status_code=404, detail="Tax rule not found")
    if rule.status != "DRAFT":
        raise HTTPException(status_code=409, detail=f"Rule is {rule.status}")
    if rule.created_by == scope.actor:
        raise HTTPException(status_code=403, detail="Maker-checker: the creator cannot approve this rule")
    overlap = db.query(TaxRule).filter(
        TaxRule.company_id == scope.company_id, TaxRule.code == rule.code, TaxRule.status == "APPROVED",
        TaxRule.id != rule.id,
        (TaxRule.effective_to.is_(None)) | (TaxRule.effective_to >= rule.effective_from),
        TaxRule.effective_from <= (rule.effective_to or date(9999, 12, 31)),
    ).all()
    if overlap:
        raise HTTPException(status_code=409, detail="Overlaps an approved rule. Set effective_to on the old version (retire it) first.")
    rule.status, rule.approved_by, rule.approved_at = "APPROVED", scope.actor, now()
    audit(db, scope, "TAX_RULE_APPROVED", "tax_rule", rule.id)
    db.commit()
    return _row(rule, TAX_FIELDS)


@router.post("/tax-rules/{rule_id}/retire")
def retire_tax_rule(rule_id: int, effective_to: date, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    if "CA" not in scope.roles:
        raise HTTPException(status_code=403, detail="Only a CA can retire tax rules")
    rule = db.query(TaxRule).filter(TaxRule.id == rule_id, TaxRule.company_id == scope.company_id).first()
    if not rule or rule.status != "APPROVED":
        raise HTTPException(status_code=404, detail="Approved tax rule not found")
    if effective_to < rule.effective_from:
        raise HTTPException(status_code=422, detail="effective_to is before effective_from")
    rule.effective_to = effective_to
    audit(db, scope, "TAX_RULE_RETIRED", "tax_rule", rule.id, {"effective_to": effective_to})
    db.commit()
    return _row(rule, TAX_FIELDS)


# ---------------- Services ----------------

SERVICE_FIELDS = ["id", "code", "name", "sac", "gst_rule_code", "revenue_account_id", "default_rate", "is_active"]


@router.get("/services")
def list_services(on: date | None = None, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    """With ?on=YYYY-MM-DD each service also carries `gst_rate`: the total GST % from the
    CA-approved rule effective on that date (None when no approved rule exists)."""
    rows = db.query(ServiceItem).filter(ServiceItem.company_id == scope.company_id).order_by(ServiceItem.code).all()
    out = [_row(s, SERVICE_FIELDS) for s in rows]
    if on:
        rates = {}
        for code in {s.gst_rule_code for s in rows}:
            rule = db.query(TaxRule).filter(
                TaxRule.company_id == scope.company_id, TaxRule.code == code, TaxRule.status == "APPROVED",
                TaxRule.effective_from <= on, (TaxRule.effective_to.is_(None)) | (TaxRule.effective_to >= on),
            ).order_by(TaxRule.effective_from.desc(), TaxRule.version.desc()).first()
            rates[code] = rule.rate if rule else None
        for r in out:
            r["gst_rate"] = rates.get(r["gst_rule_code"])
    return out


def _check_revenue_account(db, scope, account_id):
    acc = scoped_account(db, scope, account_id)
    if acc.account_type != "INCOME":
        raise HTTPException(status_code=422, detail="Revenue account must be an INCOME account")


@router.post("/services", status_code=201)
def create_service(data: ServiceItemCreate, scope: Scope = Depends(require_roles("ADMIN", "FINANCE_REVIEWER")), db: Session = Depends(get_db)):
    _check_revenue_account(db, scope, data.revenue_account_id)
    if db.query(ServiceItem).filter(ServiceItem.company_id == scope.company_id, ServiceItem.code == data.code).first():
        raise HTTPException(status_code=409, detail="Service code exists")
    item = ServiceItem(tenant_id=scope.tenant_id, company_id=scope.company_id, **data.model_dump())
    db.add(item)
    db.flush()
    audit(db, scope, "SERVICE_CREATED", "service_item", item.id, data.model_dump())
    db.commit()
    return _row(item, SERVICE_FIELDS)


@router.patch("/services/{service_id}")
def update_service(service_id: int, data: ServiceItemUpdate, scope: Scope = Depends(require_roles("ADMIN", "FINANCE_REVIEWER")), db: Session = Depends(get_db)):
    item = db.query(ServiceItem).filter(ServiceItem.id == service_id, ServiceItem.company_id == scope.company_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Service not found")
    changes = data.model_dump(exclude_unset=True)
    if "revenue_account_id" in changes:
        _check_revenue_account(db, scope, changes["revenue_account_id"])
    for k, v in changes.items():
        setattr(item, k, v)
    audit(db, scope, "SERVICE_UPDATED", "service_item", item.id, changes)
    db.commit()
    return _row(item, SERVICE_FIELDS)


# ---------------- Approval matrix ----------------

@router.get("/approval-rules")
def list_approval_rules(scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    rows = db.query(ApprovalRule).filter(ApprovalRule.company_id == scope.company_id).order_by(ApprovalRule.txn_type)
    return [_row(r, ["id", "txn_type", "role", "max_amount", "notes"]) for r in rows]


@router.post("/approval-rules", status_code=201)
def create_approval_rule(data: ApprovalRuleCreate, scope: Scope = Depends(require_roles("ADMIN")), db: Session = Depends(get_db)):
    if data.role not in ROLES:
        raise HTTPException(status_code=422, detail="Unknown role")
    rule = ApprovalRule(tenant_id=scope.tenant_id, company_id=scope.company_id, **data.model_dump())
    db.add(rule)
    db.flush()
    audit(db, scope, "APPROVAL_RULE_CREATED", "approval_rule", rule.id, data.model_dump())
    db.commit()
    return {"id": rule.id}


@router.delete("/approval-rules/{rule_id}")
def delete_approval_rule(rule_id: int, scope: Scope = Depends(require_roles("ADMIN")), db: Session = Depends(get_db)):
    rule = db.query(ApprovalRule).filter(ApprovalRule.id == rule_id, ApprovalRule.company_id == scope.company_id).first()
    if not rule:
        raise HTTPException(status_code=404, detail="Rule not found")
    audit(db, scope, "APPROVAL_RULE_DELETED", "approval_rule", rule.id, {"txn_type": rule.txn_type, "role": rule.role})
    db.delete(rule)
    db.commit()
    return {"deleted": rule_id}
