import os
from datetime import date
from decimal import Decimal

os.environ.setdefault("DATABASE_URL", "postgresql+psycopg2://postgres@/accounts_test?host=/tmp&port=5433")
os.environ.setdefault("JWT_SECRET", "test-secret")
os.environ["AUTH_REQUIRED"] = "true"

import pytest  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

# Tests drop and recreate every table. Refuse to run against anything that is not a *_test database.
_db_name = make_url(os.environ["DATABASE_URL"]).database or ""
if not _db_name.endswith("_test"):
    raise RuntimeError(f"Refusing to run tests: database '{_db_name}' does not end with _test")

from fastapi.testclient import TestClient  # noqa: E402

from app import models_registry  # noqa: E402,F401
from app.core.models import User, UserCompanyRole  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.database import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.modules.client_management.models import (  # noqa: E402
    Client, ClientBillingProfile, ClientCreditTerms, ClientTallyMapping, ClientTaxProfile,
)
from app.shared.models import Company, Tenant  # noqa: E402

PASSWORD = "correct-horse-battery"


@pytest.fixture(autouse=True)
def fresh_db():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield


class Api:
    def __init__(self, client: TestClient, tenant_id: int, company_id: int):
        self.c = client
        self.tenant_id = tenant_id
        self.company_id = company_id
        self.tokens = {}

    def login(self, email):
        r = self.c.post("/api/auth/login", json={"email": email, "password": PASSWORD})
        assert r.status_code == 200, r.text
        self.tokens[email] = r.json()["access_token"]

    def _req(self, method, who, path, company_id=None, **kw):
        params = kw.pop("params", {})
        params.update(tenant_id=self.tenant_id, company_id=company_id or self.company_id)
        headers = {"Authorization": f"Bearer {self.tokens[who]}"} if who else {}
        return self.c.request(method, path, params=params, headers=headers, **kw)

    def get(self, who, path, **kw):
        return self._req("GET", who, path, **kw)

    def post(self, who, path, **kw):
        return self._req("POST", who, path, **kw)

    def ok(self, method, who, path, status=200, **kw):
        r = self._req(method, who, path, **kw)
        assert r.status_code == status, f"{r.status_code} {r.text}"
        return r.json()


def _user(db, tenant_id, company_id, email, roles):
    u = User(tenant_id=tenant_id, email=email, full_name=email.split("@")[0], password_hash=hash_password(PASSWORD))
    db.add(u)
    db.flush()
    for role in roles:
        db.add(UserCompanyRole(user_id=u.id, company_id=company_id, role=role))
    return u


@pytest.fixture
def env():
    """Two companies under one tenant, users per role, defaults configured,
    GST rules CA-approved, one active intrastate client."""
    db = SessionLocal()
    t = Tenant(name="Amaavigo Group"); db.add(t); db.flush()
    ama = Company(tenant_id=t.id, name="Amaavigo", legal_name="Amaavigo Digital Solutions LLP", code="AMA",
                  entity_type="LLP", gstin="27ABCDE1234F1Z5", pan="ABCDE1234F", state_code="27",
                  tally_company_name="Amaavigo Digital Solutions LLP")
    pur = Company(tenant_id=t.id, name="Puratech", code="PUR", state_code="27", tally_company_name="Puratech")
    db.add_all([ama, pur]); db.flush()
    _user(db, t.id, ama.id, "admin@x.com", ["ADMIN"])
    _user(db, t.id, ama.id, "acct@x.com", ["ACCOUNTS"])
    _user(db, t.id, ama.id, "appr@x.com", ["APPROVER", "FINANCE_REVIEWER"])
    _user(db, t.id, ama.id, "ca@x.com", ["CA"])
    _user(db, t.id, ama.id, "audit@x.com", ["AUDITOR"])
    _user(db, t.id, pur.id, "pur@x.com", ["ADMIN", "ACCOUNTS", "APPROVER"])
    db.commit()
    tid, aid, pid = t.id, ama.id, pur.id
    db.close()

    api = Api(TestClient(app), tid, aid)
    api.puratech_id = pid
    for e in ["admin@x.com", "acct@x.com", "appr@x.com", "ca@x.com", "audit@x.com", "pur@x.com"]:
        api.login(e)
    api.ok("POST", "admin@x.com", "/api/foundation/setup-defaults")
    # Defaults were created by admin, so the CA may approve (different user).
    for rule in api.ok("GET", "ca@x.com", "/api/foundation/tax-rules"):
        api.ok("POST", "ca@x.com", f"/api/foundation/tax-rules/{rule['id']}/approve")
    accounts = {a["code"]: a for a in api.ok("GET", "admin@x.com", "/api/foundation/accounts")}
    api.accounts = accounts
    api.bank_id = accounts["1200"]["id"]
    api.revenue_id = accounts["4000"]["id"]
    api.expense_id = accounts["6000"]["id"]
    svc = api.ok("POST", "admin@x.com", "/api/foundation/services", status=201,
                 json={"code": "AIAUTO", "name": "AI automation services", "sac": "998314", "gst_rule_code": "GST18",
                       "revenue_account_id": api.revenue_id})
    api.service_id = svc["id"]
    api.client_id = make_client(tid, aid, "Acme Pvt Ltd", gstin="27AAACA1234A1Z1")
    return api


def make_client(tenant_id, company_id, name, gstin=None, country="India", export_classification=None, place=None):
    db = SessionLocal()
    c = Client(tenant_id=tenant_id, company_id=company_id, client_code=name[:10].upper().replace(" ", ""), legal_name=name,
               country=country, status="ACTIVE", onboarding_stage="ACTIVE")
    c.billing_profile = ClientBillingProfile(billing_email="ap@client.com", billing_address="Mumbai", currency="INR")
    c.tax_profile = ClientTaxProfile(gstin=gstin, place_of_supply=place, export_classification=export_classification)
    c.credit_terms = ClientCreditTerms(payment_terms_days=30, approval_status="APPROVED")
    c.tally_mapping = ClientTallyMapping(tally_party_ledger=name, mapping_status="MAPPED")
    db.add(c)
    db.commit()
    cid = c.id
    db.close()
    return cid


def issue_invoice(api, client_id=None, qty="1", price="100000", key="EV-1", d=None, currency="INR", rate="1"):
    inv = api.ok("POST", "acct@x.com", "/api/tax-invoices", status=201, json={
        "client_id": client_id or api.client_id, "billing_event_key": key, "invoice_date": str(d or date.today()),
        "currency": currency, "exchange_rate": rate,
        "lines": [{"service_item_id": api.service_id, "quantity": qty, "unit_price": price}]})
    api.ok("POST", "acct@x.com", f"/api/tax-invoices/{inv['id']}/submit")
    api.ok("POST", "appr@x.com", f"/api/tax-invoices/{inv['id']}/approve")
    return api.ok("POST", "acct@x.com", f"/api/tax-invoices/{inv['id']}/issue")


def D(x):
    return Decimal(str(x))
