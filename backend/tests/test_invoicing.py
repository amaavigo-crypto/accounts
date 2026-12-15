from datetime import date

from conftest import D, issue_invoice, make_client


def journal(api, jid):
    return api.ok("GET", "acct@x.com", f"/api/ledger/journals/{jid}")


def lines_by_code(j):
    return {l["account_code"]: (D(l["debit"]), D(l["credit"])) for l in j["lines"]}


def test_intrastate_invoice_cgst_sgst_and_balanced_journal(env):
    inv = issue_invoice(env)
    assert inv["supply_type"] == "INTRA"
    assert D(inv["cgst_total"]) == D(9000) and D(inv["sgst_total"]) == D(9000) and D(inv["igst_total"]) == 0
    assert D(inv["grand_total"]) == D(118000)
    assert inv["invoice_number"] == "AMA-INV-" + inv["invoice_number"].split("-")[2] + "-0001"
    j = journal(env, inv["journal_id"])
    l = lines_by_code(j)
    assert l["1100"] == (D(118000), 0)
    assert l["4000"] == (0, D(100000))
    assert l["2300"] == (0, D(9000)) and l["2301"] == (0, D(9000))
    assert j["status"] == "APPROVED" and j["voucher_type"] == "Sales"


def test_interstate_invoice_igst(env):
    cid = make_client(env.tenant_id, env.company_id, "Delhi Co", gstin="07AAACD1234A1Z1")
    inv = issue_invoice(env, client_id=cid)
    assert inv["supply_type"] == "INTER"
    assert D(inv["igst_total"]) == D(18000) and D(inv["cgst_total"]) == 0


def test_export_requires_classification_and_uses_lut(env):
    cid = make_client(env.tenant_id, env.company_id, "US Corp", country="USA")
    r = env.post("acct@x.com", "/api/tax-invoices", json={"client_id": cid, "billing_event_key": "EXP-1", "invoice_date": str(date.today()),
                 "currency": "USD", "exchange_rate": "85", "lines": [{"service_item_id": env.service_id, "quantity": 1, "unit_price": 1000}]})
    assert r.status_code == 422 and "export classification" in r.text

    cid2 = make_client(env.tenant_id, env.company_id, "UK Corp", country="UK", export_classification="EXPORT_OF_SERVICE")
    env.ok("PATCH", "admin@x.com", "/api/foundation/company", json={"lut_number": "AD270000001", "lut_valid_from": "2020-04-01", "lut_valid_to": "2099-03-31"})
    inv = issue_invoice(env, client_id=cid2, price="10000", key="EXP-2", currency="USD", rate="85")
    assert inv["supply_type"] == "EXPORT_LUT"
    assert D(inv["igst_total"]) == 0 and D(inv["grand_total"]) == D(10000) and D(inv["grand_total_base"]) == D(850000)


def test_one_billing_event_one_invoice(env):
    payload = {"client_id": env.client_id, "billing_event_key": "RETAINER-2026-12", "invoice_date": str(date.today()),
               "lines": [{"service_item_id": env.service_id, "quantity": 1, "unit_price": 5000}]}
    a = env.ok("POST", "acct@x.com", "/api/tax-invoices", status=201, json=payload)
    b = env.ok("POST", "acct@x.com", "/api/tax-invoices", status=201, json=payload)
    assert a["id"] == b["id"]


def test_maker_cannot_approve_own_invoice(env):
    env.tokens["acct2"] = env.tokens["appr@x.com"]
    inv = env.ok("POST", "appr@x.com", "/api/tax-invoices", status=201, json={
        "client_id": env.client_id, "billing_event_key": "MC-1", "invoice_date": str(date.today()),
        "lines": [{"service_item_id": env.service_id, "quantity": 1, "unit_price": 100}]})
    env.ok("POST", "appr@x.com", f"/api/tax-invoices/{inv['id']}/submit")
    r = env.post("appr@x.com", f"/api/tax-invoices/{inv['id']}/approve")
    assert r.status_code == 403 and "Maker-checker" in r.text


def test_draft_tax_rule_stops_calculation(env):
    rule = env.ok("POST", "ca@x.com", "/api/foundation/tax-rules", status=201, json={
        "tax_type": "GST", "code": "GST_NEW", "rate": "18", "effective_from": "2020-01-01"})
    svc = env.ok("POST", "admin@x.com", "/api/foundation/services", status=201, json={
        "code": "NEW", "name": "New", "sac": "998313", "gst_rule_code": "GST_NEW", "revenue_account_id": env.revenue_id})
    r = env.post("acct@x.com", "/api/tax-invoices", json={"client_id": env.client_id, "billing_event_key": "T-1", "invoice_date": str(date.today()),
                 "lines": [{"service_item_id": svc["id"], "quantity": 1, "unit_price": 100}]})
    assert r.status_code == 422 and "CA-approved" in r.text
    # creator cannot approve own rule
    r = env.post("ca@x.com", f"/api/foundation/tax-rules/{rule['id']}/approve")
    assert r.status_code == 403


def test_issued_invoice_is_immutable(env):
    inv = issue_invoice(env)
    assert env.c.delete(f"/api/tax-invoices/{inv['id']}", params={"tenant_id": env.tenant_id, "company_id": env.company_id},
                        headers={"Authorization": f"Bearer {env.tokens['acct@x.com']}"}).status_code == 409
    assert env.post("acct@x.com", f"/api/tax-invoices/{inv['id']}/issue").status_code == 409


def test_proforma_creates_no_journal(env):
    r = env.post("acct@x.com", "/api/proforma-invoices/", json={
        "client_id": env.client_id, "issue_date": str(date.today()),
        "lines": [{"description": "Advance", "quantity": 1, "unit_price": 50000, "tax_rate": 18}]})
    assert r.status_code == 200, r.text
    assert env.ok("GET", "acct@x.com", "/api/ledger/journals") == []


def test_einvoice_blocks_issue_without_irn(env):
    env.ok("PATCH", "admin@x.com", "/api/foundation/company", json={"einvoice_applicable": True})
    inv = env.ok("POST", "acct@x.com", "/api/tax-invoices", status=201, json={
        "client_id": env.client_id, "billing_event_key": "EI-1", "invoice_date": str(date.today()),
        "lines": [{"service_item_id": env.service_id, "quantity": 1, "unit_price": 1000}]})
    env.ok("POST", "acct@x.com", f"/api/tax-invoices/{inv['id']}/submit")
    env.ok("POST", "appr@x.com", f"/api/tax-invoices/{inv['id']}/approve")
    r = env.post("acct@x.com", f"/api/tax-invoices/{inv['id']}/issue")
    assert r.status_code == 422 and "IRN" in r.text
    env.ok("POST", "acct@x.com", f"/api/tax-invoices/{inv['id']}/irn", json={"irn": "a" * 64, "ack_no": "1", "ack_date": "2026-12-01T10:00:00"})
    assert env.ok("POST", "acct@x.com", f"/api/tax-invoices/{inv['id']}/issue")["status"] == "ISSUED"


def test_credit_note_limits_and_outstanding(env):
    inv = issue_invoice(env)
    r = env.post("acct@x.com", f"/api/tax-invoices/{inv['id']}/credit-notes", json={
        "note_date": str(date.today()), "reason": "DISCOUNT", "taxable_value": "100001", "idempotency_key": "cn-x"})
    assert r.status_code == 422
    cn = env.ok("POST", "acct@x.com", f"/api/tax-invoices/{inv['id']}/credit-notes", status=201, json={
        "note_date": str(date.today()), "reason": "DISCOUNT", "taxable_value": "10000", "idempotency_key": "cn-1"})
    assert D(cn["cgst"]) == D(900) and D(cn["total"]) == D(11800)
    assert env.post("acct@x.com", f"/api/tax-invoices/credit-notes/{cn['id']}/approve").status_code == 403  # maker
    cn = env.ok("POST", "appr@x.com", f"/api/tax-invoices/credit-notes/{cn['id']}/approve")
    assert cn["status"] == "ISSUED"
    ar = env.ok("GET", "acct@x.com", f"/api/receivables/invoices/{inv['ar_invoice_id']}")
    assert D(ar["outstanding_amount"]) == D(106200)
    l = lines_by_code(journal(env, cn["journal_id"]))
    assert l["4000"] == (D(10000), 0) and l["1100"] == (0, D(11800))


def test_legacy_proforma_actor_from_login_and_maker_checker(env):
    pf = env.ok("POST", "appr@x.com", "/api/proforma-invoices/", json={
        "client_id": env.client_id, "issue_date": str(date.today()),
        "lines": [{"description": "Advance", "quantity": 1, "unit_price": 1000, "tax_rate": 18}]})
    patch = lambda who, body: env.c.patch(f"/api/proforma-invoices/{pf['id']}/status",  # noqa: E731
                                          params={"tenant_id": env.tenant_id, "company_id": env.company_id},
                                          headers={"Authorization": f"Bearer {env.tokens[who]}"}, json=body)
    assert patch("appr@x.com", {"status": "PENDING_APPROVAL", "action_by": "Someone Else"}).status_code == 200
    assert patch("appr@x.com", {"status": "APPROVED"}).status_code == 403
    assert patch("acct@x.com", {"status": "APPROVED"}).status_code == 403  # no approver role
