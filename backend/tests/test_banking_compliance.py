from datetime import date

from conftest import issue_invoice


def test_bank_import_dedupe_suggest_confirm(env):
    inv = issue_invoice(env)
    r = env.ok("POST", "acct@x.com", "/api/receipts", status=201, json={
        "client_id": env.client_id, "receipt_date": str(date.today()), "bank_account_id": env.bank_id,
        "bank_reference": "UTR998877", "amount_received": "118000", "idempotency_key": "rc-bank",
        "allocations": [{"ar_invoice_id": inv["ar_invoice_id"], "amount": "118000"}]})
    env.ok("POST", "appr@x.com", f"/api/receipts/{r['id']}/approve")
    csv_text = (f"date,description,reference,withdrawal,deposit,balance\n"
                f"{date.today():%d/%m/%Y},NEFT ACME UTR998877,UTR998877,,118000.00,500000\n"
                f"{date.today():%d/%m/%Y},Bank fee,,250,,499750\n")
    files = {"file": ("st.csv", csv_text, "text/csv")}
    res = env.ok("POST", "acct@x.com", "/api/banking/statements/import", status=201, files=files, data={"bank_account_id": env.bank_id})
    assert res["added"] == 2
    res = env.ok("POST", "acct@x.com", "/api/banking/statements/import", status=201, files=files, data={"bank_account_id": env.bank_id})
    assert res["added"] == 0 and res["skipped_duplicates"] == 2
    auto = env.ok("POST", "acct@x.com", "/api/banking/reconcile/auto", params={"bank_account_id": env.bank_id})
    assert auto["suggested"] == 1
    lines = env.ok("GET", "acct@x.com", "/api/banking/lines", params={"bank_account_id": env.bank_id, "status": "SUGGESTED"})
    assert lines[0]["match_method"] == "REFERENCE"
    assert env.post("acct@x.com", f"/api/banking/lines/{lines[0]['id']}/confirm").status_code == 403
    env.ok("POST", "appr@x.com", f"/api/banking/lines/{lines[0]['id']}/confirm")
    s = env.ok("GET", "acct@x.com", "/api/banking/reconciliation-summary", params={"bank_account_id": env.bank_id})
    assert len(s["statement_items_not_in_books"]) == 1  # the bank fee still needs a journal
    assert s["book_items_not_in_statement"] == []


def test_compliance_requires_ca_and_evidence(env):
    env.ok("PATCH", "admin@x.com", "/api/foundation/company", json={"entity_type": "LLP"})
    env.ok("POST", "admin@x.com", "/api/compliance/obligations/load-baseline")
    obs = {o["code"]: o for o in env.ok("GET", "acct@x.com", "/api/compliance/obligations")}
    assert "LLP_FORM11" in obs and "DPT3" not in obs and not any(o["applicable"] for o in obs.values())
    assert env.post("admin@x.com", f"/api/compliance/obligations/{obs['GSTR3B_M']['id']}/confirm", json={"applicable": True}).status_code == 403
    env.ok("POST", "ca@x.com", f"/api/compliance/obligations/{obs['GSTR3B_M']['id']}/confirm", json={"applicable": True})
    assert env.ok("POST", "acct@x.com", "/api/compliance/tasks/generate")["created"] >= 3
    task = env.ok("GET", "acct@x.com", "/api/compliance/tasks")[0]
    r = env.c.patch(f"/api/compliance/tasks/{task['id']}", params={"tenant_id": env.tenant_id, "company_id": env.company_id},
                    headers={"Authorization": f"Bearer {env.tokens['acct@x.com']}"}, json={"status": "CLOSED"})
    assert r.status_code == 422
    r = env.c.patch(f"/api/compliance/tasks/{task['id']}", params={"tenant_id": env.tenant_id, "company_id": env.company_id},
                    headers={"Authorization": f"Bearer {env.tokens['acct@x.com']}"},
                    json={"status": "CLOSED", "filing_reference": "AA2712250001234", "payment_reference": "CIN123"})
    assert r.status_code == 200 and r.json()["status"] == "CLOSED"
    from app.database import SessionLocal
    from app.modules.compliance.routes import run_reminders
    db = SessionLocal(); n = run_reminders(db); db.commit(); db.close()
    assert n >= 1
