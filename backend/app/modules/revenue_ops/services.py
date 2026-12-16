from sqlalchemy.orm import Session

from app.core.audit import audit
from app.core.deps import Scope
from app.modules.revenue_ops.models import Contract, ContractMilestone


def release_milestones(db: Session, scope: Scope, tax_invoice_id: int):
    """A draft invoice is being deleted: its contract milestone can be billed again."""
    rows = db.query(Contract, ContractMilestone).join(ContractMilestone, ContractMilestone.contract_id == Contract.id).filter(
        Contract.company_id == scope.company_id, ContractMilestone.tax_invoice_id == tax_invoice_id).with_for_update().all()
    for contract, milestone in rows:
        milestone.tax_invoice_id = None
        milestone.status = "CANCELLED" if contract.status == "TERMINATED" else "PLANNED"
        if contract.status == "COMPLETED":
            contract.status = "ACTIVE"
        audit(db, scope, "CONTRACT_MILESTONE_RELEASED", "contract", contract.id, {"milestone": milestone.id, "tax_invoice_id": tax_invoice_id})
    db.flush()      # clear the foreign key before the invoice row goes
