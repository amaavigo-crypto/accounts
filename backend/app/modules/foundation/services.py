from datetime import date, datetime

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.deps import Scope
from app.core.models import User, UserCompanyRole
from app.core.money import D
from app.modules.foundation.models import (
    Account, ApprovalRule, FinancialPeriod, NumberSeries, TaxRule,
)
from app.shared.models import Company


def fy_code_for(d: date) -> str:
    start = d.year if d.month >= 4 else d.year - 1
    return f"{start}-{str(start + 1)[-2:]}"


def get_company(db: Session, scope: Scope) -> Company:
    return db.query(Company).filter(Company.id == scope.company_id, Company.tenant_id == scope.tenant_id).one()


def ensure_period_open(db: Session, scope: Scope, d: date) -> FinancialPeriod:
    period = db.query(FinancialPeriod).filter(
        FinancialPeriod.company_id == scope.company_id,
        FinancialPeriod.start_date <= d,
        FinancialPeriod.end_date >= d,
    ).first()
    if not period:
        raise HTTPException(status_code=422, detail=f"No financial period configured for {d}")
    if period.status == "CLOSED":
        raise HTTPException(status_code=422, detail=f"Financial year {period.fy_code} is closed")
    if period.locked_until and d <= period.locked_until:
        raise HTTPException(status_code=422, detail=f"Period is locked up to {period.locked_until}; use an authorized adjustment in an open period")
    return period


def next_number(db: Session, scope: Scope, doc_type: str, d: date) -> str:
    """Gap-free per-company/FY numbering. Row lock prevents duplicate numbers."""
    fy = fy_code_for(d)
    series = db.query(NumberSeries).filter(
        NumberSeries.company_id == scope.company_id,
        NumberSeries.doc_type == doc_type,
        NumberSeries.fy_code == fy,
    ).with_for_update().first()
    if not series:
        company = get_company(db, scope)
        code = (company.code or "CO").upper()
        short = {"TAX_INVOICE": "INV", "CREDIT_NOTE": "CN", "RECEIPT": "RCT", "JOURNAL": "JV",
                 "VENDOR_BILL": "PB", "VENDOR_PAYMENT": "PMT", "DEBIT_NOTE": "DN"}.get(doc_type, doc_type[:3])
        yy = fy.replace("-", "")[2:]
        # E-invoice document numbers are limited to 16 characters, so e-invoicing companies get the compact form.
        prefix = f"{code}{short}{yy}-" if company.einvoice_applicable and doc_type in ("TAX_INVOICE", "CREDIT_NOTE", "DEBIT_NOTE") else f"{code}-{short}-{yy}-"
        series = NumberSeries(tenant_id=scope.tenant_id, company_id=scope.company_id, doc_type=doc_type,
                              fy_code=fy, prefix=prefix, next_number=1, padding=4)
        db.add(series)
        db.flush()
        series = db.query(NumberSeries).filter(NumberSeries.id == series.id).with_for_update().one()
    number = f"{series.prefix}{series.next_number:0{series.padding}d}"
    series.next_number += 1
    return number


def account_by_role(db: Session, scope: Scope, role: str) -> Account:
    acc = db.query(Account).filter(
        Account.company_id == scope.company_id, Account.system_role == role, Account.is_active.is_(True)
    ).first()
    if not acc:
        raise HTTPException(status_code=422, detail=f"No active account mapped for system role {role}. Configure the chart of accounts.")
    return acc


def scoped_account(db: Session, scope: Scope, account_id: int) -> Account:
    acc = db.query(Account).filter(Account.id == account_id, Account.company_id == scope.company_id).first()
    if not acc:
        raise HTTPException(status_code=422, detail=f"Account {account_id} not found in this company")
    if not acc.is_active:
        raise HTTPException(status_code=422, detail=f"Account {acc.code} is inactive")
    return acc


def tax_rule(db: Session, scope: Scope, code: str, on: date) -> TaxRule:
    rule = db.query(TaxRule).filter(
        TaxRule.company_id == scope.company_id,
        TaxRule.code == code,
        TaxRule.status == "APPROVED",
        TaxRule.effective_from <= on,
        (TaxRule.effective_to.is_(None)) | (TaxRule.effective_to >= on),
    ).order_by(TaxRule.effective_from.desc(), TaxRule.version.desc()).first()
    if not rule:
        raise HTTPException(status_code=422, detail=f"No CA-approved tax rule '{code}' effective on {on}. Calculation stopped.")
    return rule


APPROVER_ROLES = ("ADMIN", "APPROVER", "FINANCE_REVIEWER")


def other_approvers(db: Session, scope: Scope) -> int:
    """Active people, other than the current user, who could approve something in this company."""
    roles = set(APPROVER_ROLES) | {r for (r,) in db.query(ApprovalRule.role).filter(ApprovalRule.company_id == scope.company_id).distinct()}
    q = db.query(User.id).join(UserCompanyRole, UserCompanyRole.user_id == User.id).filter(
        UserCompanyRole.company_id == scope.company_id, UserCompanyRole.role.in_(roles), User.is_active.is_(True))
    if scope.user:
        q = q.filter(User.id != scope.user.id)
    return q.distinct().count()


def solo_allowed(db: Session, scope: Scope) -> bool:
    return bool(scope.user and get_company(db, scope).solo_approval and other_approvers(db, scope) == 0)


def check_maker(db: Session, scope: Scope, created_by: str | None, what: str, message: str, details: dict | None = None):
    """Maker-checker. The only exception is solo approval: switched on by an ADMIN, and only while there is nobody else
    who could approve. Each use is written to the audit log as SELF_APPROVED."""
    if not created_by or created_by != scope.actor:
        return
    if not solo_allowed(db, scope):
        raise HTTPException(status_code=403, detail=message)
    audit(db, scope, "SELF_APPROVED", "self_approval", None, {"type": what, **(details or {})})


def approval_problem(db: Session, scope: Scope, txn_type: str, amount, created_by: str | None) -> str | None:
    """Why the current user cannot approve this, or None if they can. Changes nothing."""
    if scope.user is None:
        return "Approvals require a logged-in user"
    if created_by and created_by == scope.actor and not solo_allowed(db, scope):
        return "Maker-checker: you cannot approve a transaction you created"
    rules = db.query(ApprovalRule).filter(
        ApprovalRule.company_id == scope.company_id, ApprovalRule.txn_type == txn_type
    ).all()
    amount = D(amount)
    if not rules:
        return None if scope.has("APPROVER") else f"{txn_type} approval requires APPROVER role"
    for rule in rules:
        if rule.role in scope.roles and (rule.max_amount is None or amount <= D(rule.max_amount)):
            return None
    return f"No approval authority for {txn_type} of {amount}"


def check_approval(db: Session, scope: Scope, txn_type: str, amount, created_by: str | None):
    """Enforces maker-checker and the approval matrix."""
    problem = approval_problem(db, scope, txn_type, amount, created_by)
    if problem:
        raise HTTPException(status_code=403, detail=problem)
    check_maker(db, scope, created_by, txn_type, "Maker-checker: you cannot approve a transaction you created", {"amount": str(D(amount))})


def now() -> datetime:
    return datetime.utcnow()
