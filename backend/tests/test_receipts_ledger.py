from datetime import date

from conftest import D, issue_invoice


def receipt(env, ar_id, amount, tds="0", alloc=None, ref="UTR1", key="rcpt-1", charges="0"):
    body = {"client_id": env.client_id, "receipt_date": str(date.today()), "bank_account_id": env.bank_id,
            "bank_reference": ref, "amount_received": amount, "tds_amount": tds, "bank_charges": charges,
            "tds_section": "194J" if D(tds) else None, "idempotency_key": key,
            "allocations": [{"ar_invoice_id": ar_id, "amount": alloc}] if alloc else []}
    r = env.ok("POST", "acct@x.com", "/api/receipts", status=201, json=body)
    return env.ok("POST", "appr@x.com", f"/api/receipts/{r['id']}/approve")


def test_receipt_with_tds_clears_invoice(env):
    inv = issue_invoice(env)
    r = receipt(env, inv["ar_invoice_id"], "108000", tds="10000", alloc="118000")
    ar = env.ok("GET", "acct@x.com", f"/api/receivables/invoices/{inv['ar_invoice_id']}")
    assert D(ar["outstanding_amount"]) == 0
    j = env.ok("GET", "acct@x.com", f"/api/ledger/journals/{r['journal_id']}")
    by = {l["account_code"]: (D(l["debit"]), D(l["credit"])) for l in j["lines"]}
    assert by["1200"] == (D(108000), 0) and by["1300"] == (D(10000), 0) and by["1100"] == (0, D(118000))


def test_partial_receipt_and_over_allocation(env):
    inv = issue_invoice(env)
    receipt(env, inv["ar_invoice_id"], "50000", alloc="50000")
    ar = env.ok("GET", "acct@x.com", f"/api/receivables/invoices/{inv['ar_invoice_id']}")
    assert D(ar["outstanding_amount"]) == D(68000)
    r = env.post("acct@x.com", "/api/receipts", json={"client_id": env.client_id, "receipt_date": str(date.today()),
                 "bank_account_id": env.bank_id, "bank_reference": "UTR2", "amount_received": "70000", "idempotency_key": "rcpt-2",
                 "allocations": [{"ar_invoice_id": inv["ar_invoice_id"], "amount": "70000"}]})
    assert r.status_code == 422


def test_duplicate_bank_reference_blocked(env):
    inv = issue_invoice(env)
    receipt(env, inv["ar_invoice_id"], "1000", alloc="1000", ref="SAME")
    r = env.post("acct@x.com", "/api/receipts", json={"client_id": env.client_id, "receipt_date": str(date.today()),
                 "bank_account_id": env.bank_id, "bank_reference": "SAME", "amount_received": "1000", "idempotency_key": "other"})
    assert r.status_code == 409


def test_excess_becomes_advance_and_can_be_applied(env):
    r = receipt(env, None, "20000")  # pure advance
    assert D(r["advance_amount"]) == D(20000)
    exc = env.ok("GET", "ca@x.com", "/api/governance/exceptions")
    assert any(e["code"] == "GST_ON_ADVANCE_REVIEW" for e in exc)
    inv = issue_invoice(env)
    res = env.ok("POST", "appr@x.com", f"/api/receipts/{r['id']}/apply-advance", json={
        "ar_invoice_id": inv["ar_invoice_id"], "amount": "20000", "application_date": str(date.today()), "idempotency_key": "ap1"})
    assert D(res["advance_available"]) == 0
    ar = env.ok("GET", "acct@x.com", f"/api/receivables/invoices/{inv['ar_invoice_id']}")
    assert D(ar["outstanding_amount"]) == D(98000)


def test_manual_journal_balance_approval_and_reports(env):
    bad = env.post("acct@x.com", "/api/ledger/journals", json={"entry_date": str(date.today()), "narration": "bad", "idempotency_key": "bad-1",
                   "lines": [{"account_id": env.expense_id, "debit": "100"}, {"account_id": env.bank_id, "credit": "90"}]})
    assert bad.status_code == 422 and "Unbalanced" in bad.text
    j = env.ok("POST", "acct@x.com", "/api/ledger/journals", status=201, json={
        "entry_date": str(date.today()), "narration": "Office rent", "idempotency_key": "rent-1",
        "lines": [{"account_id": env.expense_id, "debit": "25000"}, {"account_id": env.bank_id, "credit": "25000"}]})
    assert j["status"] == "PENDING_APPROVAL"
    assert env.post("acct@x.com", f"/api/ledger/journals/{j['id']}/approve").status_code == 403
    env.ok("POST", "appr@x.com", f"/api/ledger/journals/{j['id']}/approve")
    issue_invoice(env)
    tb = env.ok("GET", "acct@x.com", "/api/ledger/reports/trial-balance")
    assert tb["balanced"] is True
    bs = env.ok("GET", "acct@x.com", "/api/ledger/reports/balance-sheet")
    assert bs["balanced"] is True
    pl = env.ok("GET", "acct@x.com", "/api/ledger/reports/profit-loss")
    assert D(pl["net_profit"]) == D(75000)
    # reversal
    rev = env.ok("POST", "appr@x.com", f"/api/ledger/journals/{j['id']}/reverse", json={"reversal_date": str(date.today()), "reason": "wrong"})
    assert rev["reversal_of_id"] == j["id"]
    assert env.post("appr@x.com", f"/api/ledger/journals/{j['id']}/reverse", json={"reversal_date": str(date.today()), "reason": "again"}).status_code == 409


def test_locked_period_blocks_posting(env):
    periods = env.ok("GET", "acct@x.com", "/api/foundation/periods")
    env.ok("POST", "appr@x.com", f"/api/foundation/periods/{periods[0]['id']}/lock", json={"locked_until": str(date.today())})
    r = env.post("acct@x.com", "/api/ledger/journals", json={"entry_date": str(date.today()), "narration": "late", "idempotency_key": "late-1",
                 "lines": [{"account_id": env.expense_id, "debit": "1"}, {"account_id": env.bank_id, "credit": "1"}]})
    assert r.status_code == 422 and "locked" in r.text


def test_company_isolation_and_auditor_read_only(env):
    # Puratech user cannot read Amaavigo
    assert env.get("pur@x.com", "/api/ledger/journals").status_code == 403
    assert env.get("pur@x.com", "/api/ledger/journals", company_id=env.puratech_id).status_code == 200
    # Amaavigo accountant cannot act on Puratech
    assert env.get("acct@x.com", "/api/tax-invoices", company_id=env.puratech_id).status_code == 403
    # no token
    assert env.get(None, "/api/receivables/invoices").status_code == 401
    # auditor reads legacy, cannot write legacy
    assert env.get("audit@x.com", "/api/vendors/").status_code == 200
    assert env.post("audit@x.com", "/api/vendors/", json={"name": "V"}).status_code == 403


def test_vendor_bill_posting_with_tds(env):
    v = env.ok("POST", "acct@x.com", "/api/vendors/", json={"name": "Cloud Co", "email": "c@c.com"})
    vid = v.get("id") or v.get("vendor", {}).get("id")
    bill = env.ok("POST", "acct@x.com", "/api/payables/bills", json={"vendor_id": vid, "bill_number": "CC-1",
                  "bill_date": str(date.today()), "due_date": str(date.today()), "subtotal": "10000", "tax_amount": "1800"})
    bid = bill.get("id") or bill.get("bill_id")
    req = env.ok("POST", "acct@x.com", f"/api/payables-posting/bills/{bid}", status=201, json={
        "expense_account_id": env.expense_id, "cgst": "900", "sgst": "900", "tds_amount": "1000", "tds_section": "194J"})
    assert env.post("acct@x.com", f"/api/payables-posting/{req['id']}/approve").status_code == 403
    done = env.ok("POST", "appr@x.com", f"/api/payables-posting/{req['id']}/approve")
    j = env.ok("GET", "acct@x.com", f"/api/ledger/journals/{done['journal_id']}")
    by = {l["account_code"]: (D(l["debit"]), D(l["credit"])) for l in j["lines"]}
    assert by["2100"] == (0, D(10800)) and by["2310"] == (0, D(1000)) and by["6000"] == (D(10000), 0)
    # posted bill cannot be edited
    r = env.c.patch(f"/api/payables/bills/{bid}", params={"tenant_id": env.tenant_id, "company_id": env.company_id},
                    headers={"Authorization": f"Bearer {env.tokens['acct@x.com']}"}, json={"description": "x"})
    assert r.status_code == 409
