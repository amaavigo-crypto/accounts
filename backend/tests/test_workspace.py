"""Home, search, history, solo approval, draft editing and the one-page bill flow."""
from datetime import date, timedelta

from tests.conftest import D, PASSWORD, issue_invoice, make_client
from tests.test_new_modules import add_bill, add_vendor, contract_body, post_bill

T = str(date.today())


def _draft(env, who="acct@x.com", key="W-1", price="1000", **kw):
    return {"client_id": kw.get("client_id", env.client_id), "billing_event_key": key, "invoice_date": T,
            "lines": [{"service_item_id": env.service_id, "quantity": "1", "unit_price": price}]}


def _user(env, email, roles):
    env.ok("POST", "admin@x.com", "/api/auth/users", status=201, json={"email": email, "full_name": email.split("@")[0], "password": PASSWORD, "roles": roles})
    env.login(email)


def _kinds(env, who):
    return [t["kind"] for t in env.ok("GET", who, "/api/workspace/home")["todos"]]


def test_home_shows_each_person_their_own_work(env):
    inv = env.ok("POST", "acct@x.com", "/api/tax-invoices", status=201, json=_draft(env))
    assert "draft_invoice" in _kinds(env, "acct@x.com")
    env.ok("POST", "acct@x.com", f"/api/tax-invoices/{inv['id']}/submit")
    assert "approve_invoice" in _kinds(env, "appr@x.com")
    assert "approve_invoice" not in _kinds(env, "acct@x.com")
    _user(env, "sales@example.com", ["SALES"])
    home = env.ok("GET", "sales@example.com", "/api/workspace/home")
    assert home["money"] is None
    assert env.ok("GET", "audit@x.com", "/api/workspace/home")["todos"] == []
    assert _kinds(env, "acct@x.com").count("approve_invoice") == 0


def test_home_money_matches_open_items(env):
    issue_invoice(env)
    bid = add_bill(env, add_vendor(env, "V", None), "B-1")
    post_bill(env, bid)
    m = env.ok("GET", "acct@x.com", "/api/workspace/home")["money"]
    assert D(m["owed_to_you"]) == 118000 and D(m["owed_to_you_late"]) == 0 and D(m["you_owe"]) == 11800 and D(m["you_owe_week"]) == 11800
    assert "pay_bill" in _kinds(env, "acct@x.com")


def test_search_is_company_scoped_and_hides_purchases_from_sales(env):
    inv = issue_invoice(env)
    add_bill(env, add_vendor(env, "Zeta Cloud", None), "B-77")
    find = lambda who, q, **kw: [r["type"] for r in env.ok("GET", who, "/api/workspace/search", params={"q": q}, **kw)]  # noqa: E731
    assert "Invoice" in find("acct@x.com", inv["invoice_number"]) and "Client" in find("acct@x.com", "acme")
    assert "Invoice" in find("acct@x.com", "1,18,000") and find("acct@x.com", "%%") == []
    assert set(find("acct@x.com", "zeta")) == {"Bill", "Vendor"}
    _user(env, "sales@example.com", ["SALES"])
    assert find("sales@example.com", "zeta") == []
    assert find("pur@x.com", "acme", company_id=env.puratech_id) == []


def test_history_names_people_and_respects_company(env):
    inv = issue_invoice(env)
    rows = env.ok("GET", "acct@x.com", "/api/workspace/history", params={"entity_type": "tax_invoice", "entity_id": inv["id"]})
    assert [r["action"] for r in rows] == ["TAX_INVOICE_ISSUED", "TAX_INVOICE_APPROVED", "TAX_INVOICE_SUBMITTED", "TAX_INVOICE_DRAFTED"]
    assert rows[1]["who"] == "appr"
    assert env.get("pur@x.com", "/api/workspace/history", company_id=env.puratech_id, params={"entity_type": "tax_invoice", "entity_id": inv["id"]}).status_code == 404


def test_draft_can_be_edited_and_editor_becomes_maker(env):
    inv = env.ok("POST", "acct@x.com", "/api/tax-invoices", status=201, json=_draft(env))
    out = env.ok("PUT", "appr@x.com", f"/api/tax-invoices/{inv['id']}", json=_draft(env, price="2000"))
    assert out["id"] == inv["id"] and D(out["grand_total"]) == 2360 and len(out["lines"]) == 1 and out["created_by"] == "appr@x.com"
    env.ok("POST", "acct@x.com", f"/api/tax-invoices/{inv['id']}/submit")
    assert env.post("appr@x.com", f"/api/tax-invoices/{inv['id']}/approve").status_code == 403
    assert env.ok("GET", "appr@x.com", f"/api/tax-invoices/{inv['id']}")["approval"]["can_approve"] is False
    assert env._req("PUT", "acct@x.com", f"/api/tax-invoices/{inv['id']}", json=_draft(env)).status_code == 409


def test_draft_allowed_before_client_is_active_but_not_submission(env):
    from app.database import SessionLocal
    from app.modules.client_management.models import Client
    cid = make_client(env.tenant_id, env.company_id, "New Co", gstin="27AAACN1234A1Z1")
    db = SessionLocal(); db.get(Client, cid).status = "DRAFT"; db.commit(); db.close()
    inv = env.ok("POST", "acct@x.com", "/api/tax-invoices", status=201, json=_draft(env, client_id=cid))
    r = env.post("acct@x.com", f"/api/tax-invoices/{inv['id']}/submit")
    assert r.status_code == 422 and "ACTIVE" in r.text


def test_solo_approval_only_for_a_single_approver_and_is_listed(env):
    on = lambda: env._req("PATCH", "admin@x.com", "/api/foundation/company", json={"solo_approval": True})  # noqa: E731
    assert on().status_code == 422                     # appr@x.com can approve too
    users = env.ok("GET", "admin@x.com", "/api/auth/users")
    appr = next(u for u in users if u["email"] == "appr@x.com")
    inv = env.ok("POST", "admin@x.com", "/api/tax-invoices", status=201, json=_draft(env))
    env.ok("POST", "admin@x.com", f"/api/tax-invoices/{inv['id']}/submit")
    env.ok("PUT", "admin@x.com", f"/api/auth/users/{appr['id']}/roles", json={"roles": ["ACCOUNTS"]})
    assert env.post("admin@x.com", f"/api/tax-invoices/{inv['id']}/approve").status_code == 403   # still off
    assert on().status_code == 200
    assert env.post("acct@x.com", f"/api/tax-invoices/{inv['id']}/approve").status_code == 403    # not an approver
    assert env.ok("GET", "admin@x.com", f"/api/tax-invoices/{inv['id']}")["approval"] == {"can_approve": True, "reason": None, "own": True}
    env.ok("POST", "admin@x.com", f"/api/tax-invoices/{inv['id']}/approve")
    c = env.ok("POST", "admin@x.com", "/api/contracts", status=201, json=contract_body(env))
    env.ok("POST", "admin@x.com", f"/api/contracts/{c['id']}/activate")
    month = date.today().strftime("%Y-%m")
    rows = env.ok("GET", "ca@x.com", "/api/governance/self-approved", params={"month": month})
    assert [r["details"]["type"] for r in rows] == ["TAX_INVOICE", "CONTRACT"]
    # a second approver joins: the exception stops working although the switch is still on
    env.ok("PUT", "admin@x.com", f"/api/auth/users/{appr['id']}/roles", json={"roles": ["APPROVER"]})
    inv2 = env.ok("POST", "admin@x.com", "/api/tax-invoices", status=201, json=_draft(env, key="W-2"))
    env.ok("POST", "admin@x.com", f"/api/tax-invoices/{inv2['id']}/submit")
    assert env.post("admin@x.com", f"/api/tax-invoices/{inv2['id']}/approve").status_code == 403


def test_bill_suggestion_uses_state_and_last_bill(env):
    vid = add_vendor(env, "V", "29AAACV1234A1Z1")
    b1 = add_bill(env, vid, "B-1")
    s = env.ok("GET", "acct@x.com", f"/api/payables-posting/bills/{b1}/workflow")["suggestion"]
    assert D(s["igst"]) == 1800 and D(s["cgst"]) == 0 and s["expense_account_id"] is None and D(s["tds_amount"]) == 0
    local = add_vendor(env, "L", "27AAACL1234A1Z1")
    b2 = add_bill(env, local, "L-1")
    post_bill(env, b2, tds="1000", section="194J")
    b3 = add_bill(env, local, "L-2", subtotal="20000", tax="3600")
    s = env.ok("GET", "acct@x.com", f"/api/payables-posting/bills/{b3}/workflow")["suggestion"]
    assert D(s["cgst"]) == D(s["sgst"]) == 1800 and s["expense_account_id"] == env.expense_id
    assert D(s["tds_amount"]) == 2000 and s["tds_section"] == "194J" and s["from_bill"] == "L-1"


def test_pay_in_one_step_refuse_and_remove(env):
    bid = add_bill(env, add_vendor(env, "V", None), "B-1")
    pay = {"amount": "11800", "payment_date": T, "bank_account_id": env.bank_id, "reference": "UTR-1"}
    url = f"/api/payables-posting/bills/{bid}/pay"
    assert env.post("acct@x.com", url, json=pay).status_code == 409        # not booked yet
    post_bill(env, bid)
    assert env.post("acct@x.com", url, json={**pay, "amount": "11801"}).status_code == 422
    req = env.ok("POST", "acct@x.com", url, status=201, json=pay)
    assert env.post("acct@x.com", url, json={**pay, "amount": "1"}).status_code == 422
    flow = env.ok("GET", "appr@x.com", f"/api/payables-posting/bills/{bid}/workflow")["requests"][0]
    assert flow["can_approve"] and D(flow["amount"]) == 11800
    rm = f"/api/payables-posting/payments/{req['vendor_payment_id']}"
    assert env._req("DELETE", "acct@x.com", rm).status_code == 409         # waiting for approval
    env.ok("POST", "appr@x.com", f"/api/payables-posting/{req['id']}/reject")
    env.ok("DELETE", "acct@x.com", rm)
    assert D(env.ok("GET", "acct@x.com", f"/api/payables/bills/{bid}")["outstanding"]) == 11800
    req = env.ok("POST", "acct@x.com", url, status=201, json=pay)
    env.ok("POST", "appr@x.com", f"/api/payables-posting/{req['id']}/approve")
    assert env._req("DELETE", "acct@x.com", f"/api/payables-posting/payments/{req['vendor_payment_id']}").status_code == 409


def test_vendor_pan_and_state_can_be_saved(env):
    v = env.ok("POST", "acct@x.com", "/api/vendors/", json={"name": "P", "pan": "ABCDE1234F", "state_code": "27"})
    env.ok("PATCH", "acct@x.com", f"/api/vendors/{v['id']}", json={"tally_ledger_name": "P Ltd"})
    row = next(x for x in env.ok("GET", "acct@x.com", "/api/vendors/") if x["id"] == v["id"])
    assert (row["pan"], row["state_code"], row["tally_ledger_name"]) == ("ABCDE1234F", "27", "P Ltd")
    assert env.post("acct@x.com", "/api/vendors/", json={"name": "Q", "pan": "bad"}).status_code == 422


def test_home_lists_late_and_long_lists_are_cut(env):
    old = date.today() - timedelta(days=60)
    for n in range(7):
        try:
            issue_invoice(env, key=f"L-{n}", d=old)
        except AssertionError:      # previous FY not configured when the test runs in April/May
            return
    rows = [t for t in env.ok("GET", "acct@x.com", "/api/workspace/home")["todos"] if t["kind"] == "late_client"]
    assert len(rows) == 6 and rows[-1]["title"] == "2 more like this" and "days late" in rows[0]["why"]
