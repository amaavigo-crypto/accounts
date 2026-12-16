"""Source documents stay in step with the books: credit notes + forex, reversals, deleted drafts, AP roles."""
from datetime import date

from tests.conftest import D, PASSWORD, issue_invoice, make_client
from tests.test_new_modules import add_bill, add_vendor, contract_body, post_bill

T = str(date.today())


def _usd_invoice(env):
    env.ok("PATCH", "admin@x.com", "/api/foundation/company", json={"lut_number": "L1", "lut_valid_from": "2020-01-01", "lut_valid_to": "2099-01-01"})
    cid = make_client(env.tenant_id, env.company_id, "US Co", country="USA", export_classification="EXPORT_OF_SERVICE")
    return issue_invoice(env, client_id=cid, price="1000", currency="USD", rate="80")


def _credit(env, inv, amount, key):
    n = env.ok("POST", "acct@x.com", f"/api/tax-invoices/{inv['id']}/credit-notes", status=201, json={
        "idempotency_key": key, "note_date": T, "reason": "DISCOUNT", "taxable_value": amount})
    env.ok("POST", "appr@x.com", f"/api/tax-invoices/credit-notes/{n['id']}/approve")


def _remit(env, inv, usd, inr, ref):
    r = env.ok("POST", "acct@x.com", "/api/forex/remittances", status=201, json={
        "ar_invoice_id": inv["ar_invoice_id"], "receipt_date": T, "bank_account_id": env.bank_id, "bank_reference": ref,
        "foreign_amount": usd, "inr_received": inr, "idempotency_key": ref})
    return env.ok("POST", "appr@x.com", f"/api/forex/remittances/{r['id']}/approve")


def _balance(env, code):
    rows = env.ok("GET", "acct@x.com", f"/api/ledger/reports/ledger/{env.accounts[code]['id']}")
    return D(rows["closing_balance"])


def _reverse(env, jid):
    return env.post("appr@x.com", f"/api/ledger/journals/{jid}/reverse", json={"reversal_date": T, "reason": "wrong entry"})


def _bill(env, bid):
    return env.ok("GET", "acct@x.com", f"/api/payables/bills/{bid}")


def _post_payment(env, bid, amount):
    p = env.ok("POST", "acct@x.com", f"/api/payables/bills/{bid}/payments", json={"amount": amount, "payment_date": T, "reference": "UTR-77"})
    q = env.ok("POST", "acct@x.com", f"/api/payables-posting/payments/{p['payment_id']}", status=201, json={"bank_account_id": env.bank_id})
    return env.ok("POST", "appr@x.com", f"/api/payables-posting/{q['id']}/approve")


def test_final_remittance_after_credit_note_has_no_false_forex_loss(env):
    inv = _usd_invoice(env)
    _credit(env, inv, "200", "cn-1")
    assert D(env.ok("GET", "acct@x.com", "/api/forex/open-invoices")[0]["carrying_inr"]) == 64000
    r = _remit(env, inv, "800", "64000", "FX-1")
    assert D(r["book_value"]) == 64000 and D(r["fx_difference"]) == 0
    assert _balance(env, "1100") == 0


def test_credit_note_between_partial_remittances(env):
    inv = _usd_invoice(env)
    _remit(env, inv, "500", "41000", "FX-1")
    _credit(env, inv, "200", "cn-1")
    r = _remit(env, inv, "300", "24000", "FX-2")
    assert D(r["book_value"]) == 24000 and D(r["fx_difference"]) == 0
    assert _balance(env, "1100") == 0


def test_forex_receipt_journal_cannot_be_reversed(env):
    r = _remit(env, _usd_invoice(env), "1000", "80000", "FX-1")
    assert _reverse(env, r["journal_id"]).status_code == 409
    assert _balance(env, "1100") == 0


def test_reversed_bill_can_be_corrected_and_posted_again(env):
    bid = add_bill(env, add_vendor(env, "V", None), "B-1")
    first = post_bill(env, bid, tds="1000", section="194J")
    assert _reverse(env, first["journal_id"]).status_code == 200
    b = _bill(env, bid)
    assert b["journal_id"] is None and D(b["tds_amount"]) == 0 and D(b["outstanding"]) == 11800
    second = post_bill(env, bid)
    assert second["journal_id"] != first["journal_id"]
    assert _bill(env, bid)["journal_id"] == second["journal_id"]
    assert abs(_balance(env, "2100")) == 11800


def test_reversed_payment_reopens_bill_and_bill_waits_for_its_payments(env):
    bid = add_bill(env, add_vendor(env, "V", None), "B-1")
    posted = post_bill(env, bid)
    pay = _post_payment(env, bid, "11800")
    assert D(_bill(env, bid)["outstanding"]) == 0
    assert _reverse(env, posted["journal_id"]).status_code == 409
    assert _bill(env, bid)["journal_id"] == posted["journal_id"]
    assert _reverse(env, pay["journal_id"]).status_code == 200
    b = _bill(env, bid)
    assert D(b["outstanding"]) == 11800 and b["payments"] == []
    assert abs(_balance(env, "2100")) == 11800
    log = env.ok("GET", "audit@x.com", "/api/governance/audit", params={"entity_type": "vendor_payment"})
    assert any(a["action"] == "VENDOR_PAYMENT_REVERSED" and a["details"]["reference"] == "UTR-77" for a in log)
    _post_payment(env, bid, "11800")
    assert _balance(env, "2100") == 0


def test_reversed_advance_application_restores_advance_and_invoice(env):
    r = env.ok("POST", "acct@x.com", "/api/receipts", status=201, json={
        "client_id": env.client_id, "receipt_date": T, "bank_account_id": env.bank_id, "bank_reference": "ADV-1",
        "amount_received": "118000", "idempotency_key": "adv-1"})
    env.ok("POST", "appr@x.com", f"/api/receipts/{r['id']}/approve")
    inv = issue_invoice(env)
    done = env.ok("POST", "appr@x.com", f"/api/receipts/{r['id']}/apply-advance", json={
        "ar_invoice_id": inv["ar_invoice_id"], "amount": "118000", "application_date": T, "idempotency_key": "app-1"})
    assert _reverse(env, done["journal_id"]).status_code == 200
    assert D(env.ok("GET", "acct@x.com", "/api/receipts/advances")[0]["available"]) == 118000
    ar = env.ok("GET", "acct@x.com", f"/api/receivables/invoices/{inv['ar_invoice_id']}")
    assert D(ar["outstanding_amount"]) == 118000 and ar["status"] != "PAID"


def test_deleting_contract_draft_lets_the_milestone_be_billed_again(env):
    body = contract_body(env)
    body["milestones"] = body["milestones"][:1]
    c = env.ok("POST", "acct@x.com", "/api/contracts", status=201, json=body)
    env.ok("POST", "appr@x.com", f"/api/contracts/{c['id']}/activate")
    url = f"/api/contracts/{c['id']}/milestones/{c['milestones'][0]['id']}/bill"
    first = env.ok("POST", "acct@x.com", url, json={})
    assert first["contract"]["status"] == "COMPLETED"
    env.ok("DELETE", "acct@x.com", f"/api/tax-invoices/{first['tax_invoice_id']}")
    c = env.ok("GET", "acct@x.com", f"/api/contracts/{c['id']}")
    assert c["status"] == "ACTIVE" and c["milestones"][0]["status"] == "PLANNED" and c["milestones"][0]["tax_invoice_id"] is None
    assert env.ok("POST", "acct@x.com", url, json={})["tax_invoice_id"] != first["tax_invoice_id"]


def test_only_finance_roles_change_vendors_bills_and_payments(env):
    bid = add_bill(env, add_vendor(env, "V", None), "B-1")
    env.ok("POST", "admin@x.com", "/api/auth/users", status=201, json={"email": "sales@example.com", "full_name": "S", "password": PASSWORD, "roles": ["SALES"]})
    env.login("sales@example.com")
    for who in ("sales@example.com", "ca@x.com"):
        assert env.post(who, "/api/vendors/", json={"name": "X"}).status_code == 403
        assert env.post(who, "/api/payables/bills", json={"vendor_id": 1, "bill_number": "Z", "bill_date": T, "due_date": T, "subtotal": "1", "tax_amount": "0"}).status_code == 403
        assert env.post(who, f"/api/payables/bills/{bid}/payments", json={"amount": "1", "payment_date": T}).status_code == 403
        assert env._req("PATCH", who, f"/api/payables/bills/{bid}/cancel").status_code == 403
        assert env.ok("GET", who, "/api/payables/bills")
    env.ok("POST", "acct@x.com", "/api/vendors/", json={"name": "X"})
