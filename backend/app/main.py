from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import models_registry  # noqa: F401  registers all SQLAlchemy models
from app.core.config import settings
from app.core.deps import legacy_guard, payables_guard
from app.database import test_database_connection

from app.core.auth_routes import router as auth_router
from app.core.exception_routes import router as governance_router
from app.modules.accounts_payable.routes import router as payables_router
from app.modules.vendor_management.routes import router as vendors_router
from app.modules.invoice_processing.routes import router as invoices_router
from app.modules.client_management.routes import router as clients_router
from app.modules.proforma_invoices.routes import router as proforma_router
from app.modules.accounts_receivable.routes import router as receivables_router
from app.modules.foundation.routes import router as foundation_router
from app.modules.ledger.routes import router as ledger_router
from app.modules.integrations.tally.routes import router as tally_router
from app.modules.tax_invoices.routes import router as tax_invoice_router
from app.modules.receipts.routes import router as receipts_router
from app.modules.payables_posting.routes import router as payables_posting_router
from app.modules.reporting.routes import router as reporting_router
from app.modules.banking.routes import router as banking_router
from app.modules.compliance.routes import router as compliance_router
from app.modules.revenue_ops.routes import contracts as contracts_router, recurring as recurring_router
from app.modules.forex.routes import router as forex_router
from app.modules.gstr2b.routes import router as gstr2b_router
from app.modules.tds.routes import router as tds_router
from app.modules.budgets.routes import router as budgets_router
from app.modules.einvoice.routes import router as einvoice_router
from app.modules.workspace.routes import router as workspace_router
from app.modules.payroll.routes import router as payroll_router

app = FastAPI(title="Bookkeeping & Accounts Automation", version="2.2.0")


@app.on_event("startup")
def _resume_invoice_jobs():
    from app.modules.invoice_processing.pipeline import recover_stuck_jobs
    recover_stuck_jobs()

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Pre-existing modules: now authenticated and company-scoped.
for payables in (payables_router, vendors_router):
    app.include_router(payables, dependencies=[Depends(payables_guard)])
for legacy in (invoices_router, clients_router, proforma_router, receivables_router):
    app.include_router(legacy, dependencies=[Depends(legacy_guard)])

for router in (auth_router, governance_router, foundation_router, ledger_router, tally_router,
               tax_invoice_router, receipts_router, payables_posting_router, reporting_router,
               banking_router, compliance_router, contracts_router, recurring_router, forex_router, gstr2b_router,
               tds_router, budgets_router, einvoice_router, workspace_router, payroll_router):
    app.include_router(router)


@app.get("/")
def home():
    return {"message": "AI Bookkeeping API is running"}


@app.get("/health/db")
def database_health():
    try:
        version = test_database_connection()
        return {"status": "connected", "version": version}
    except Exception as error:
        return {"status": "error", "message": str(error)}
