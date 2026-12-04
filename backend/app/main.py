from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.database import test_database_connection
from app import models_registry

from app.modules.accounts_payable.routes import router as payables_router
from app.modules.vendor_management.routes import router as vendors_router
from app.modules.invoice_processing.routes import router as invoices_router
from app.modules.client_management.routes import router as clients_router
from app.modules.proforma_invoices.routes import router as proforma_router
from app.modules.accounts_receivable.routes import router as receivables_router

app = FastAPI(
    title="AI Bookkeeping & Accounts Automation",
    version="1.0.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register module routers
app.include_router(payables_router)
app.include_router(vendors_router)
app.include_router(invoices_router)
app.include_router(clients_router)
app.include_router(proforma_router)
app.include_router(receivables_router)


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
