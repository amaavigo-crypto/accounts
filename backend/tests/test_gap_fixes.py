"""Links between modules that were missing: TDS challans, GST payment and ITC check, compliance evidence, bank lines without a
book entry, vendor payments recorded outside the posting flow, and payroll from the HR system."""
from datetime import date

import pytest

from app.database import SessionLocal
from app.modules.compliance.models import ComplianceObligation, ComplianceTask
from tests.conftest import D, issue_invoice
from tests.test_new_modules import add_bill, add_vendor, fy_of, post_bill, quarter_of

T = str(date.today())
PERIOD = date.today().strftime("%Y-%m")
FY0 = date.today().year if date.today().month >= 4 else date.today().year - 1      # the financial period the test company has
PAY_MONTH, NEXT = f"{FY0}-05", f"{FY0}-06"                                          # May payroll, paid in June


def _approve_journal(env, jid):
    return env.ok("POST", "appr@x.com", f"/api/ledger/journals/{jid}/approve")


def _ledger_closing(env, code):
    return D(env.ok("GET", "acct@x.com", f"/api/ledger/reports/ledger/{env.accounts[code]['id']}")["closing_balance"])


def _roles(env):
    return {a["system_role"]: a for a in env.ok("GET", "admin@x.com", "/api/foundation/accounts") if a["system_role"]}


# ---------------------------------------------------------------- 1. TDS
def _challan(env, **extra):
    body = {"fy_code": fy_of(date.today()), "quarter": quarter_of(date.today()), "section": "194J", "bsr_code": "1234567",
            "challan_serial": "00001", "deposit_date": T, "tax_amount": "1000"}
    body.update(extra)
    return env.ok("POST", "acct@x.com", "/api/tds/challans", status=201, json=body)


def _tds_bill(env):
    vid = add_vendor(env, "Consultant", "27AAAAA0000A1Z5", pan="AAAAA0000A")
    post_bill(env, add_bill(env, vid, "B-TDS"), tds="1000", section="194J")


def test_tds_challan_posts_journal_and_clears_tds_payable(env):
    _tds_bill(env)
    payable = env.accounts["2310"]["id"]
    before = D(env.ok("GET", "acct@x.com", f"/api/ledger/reports/ledger/{payable}")["closing_balance"])
    c = _challan(env, bank_account_id=env.bank_id, interest="50")
    assert c["journal_id"]
    j = env.ok("GET", "acct@x.com", f"/api/ledger/journals/{c['journal_id']}")
    assert j["status"] == "PENDING_APPROVAL" and j["source_type"] == "TDS_CHALLAN"
    lines = {l["account_code"]: (D(l["debit"]), D(l["credit"])) for l in j["lines"]}
    assert lines["2310"] == (1000, 0) and lines["6400"] == (50, 0) and lines["1200"] == (0, 1050)
    _approve_journal(env, c["journal_id"])
    after = D(env.ok("GET", "acct@x.com", f"/api/ledger/reports/ledger/{payable}")["closing_balance"])
    assert abs(before) - abs(after) == 1000
    assert abs(after) == 0


def test_tds_challan_without_bank_is_posted_later_once_and_can_be_unposted(env):
    c = _challan(env)
    assert c["journal_id"] is None
    r = env.ok("POST", "acct@x.com", f"/api/tds/challans/{c['id']}/post", status=201, json={"bank_account_id": env.bank_id})
    assert r["journal_id"]
    assert env.post("acct@x.com", f"/api/tds/challans/{c['id']}/post", json={"bank_account_id": env.bank_id}).status_code == 409
    _approve_journal(env, r["journal_id"])
    env.ok("POST", "appr@x.com", f"/api/ledger/journals/{r['journal_id']}/reverse", json={"reversal_date": T, "reason": "wrong bank"})
    row = [x for x in env.ok("GET", "acct@x.com", "/api/tds/challans") if x["id"] == c["id"]][0]
    assert row["journal_id"] is None


def test_tds_challan_rejects_non_bank_account(env):
    assert env.post("acct@x.com", "/api/tds/challans", json={
        "fy_code": fy_of(date.today()), "quarter": quarter_of(date.today()), "section": "194J", "bsr_code": "1234567",
        "challan_serial": "00002", "deposit_date": T, "tax_amount": "10", "bank_account_id": env.expense_id}).status_code == 422


# ---------------------------------------------------------------- 2. GST
def _gst_setup(env):
    vid = add_vendor(env, "Supplier", "27BBBBB0000B1Z5", pan="BBBBB0000B")
    post_bill(env, add_bill(env, vid, "B-GST"))                      # input CGST 900, SGST 900
    issue_invoice(env, price="100000")                               # output CGST 9000, SGST 9000


def test_itc_reconciliation_reads_books_and_flags_missing_2b(env):
    _gst_setup(env)
    r = env.ok("GET", "acct@x.com", "/api/gstr2b/itc-reconciliation", params={"period": PERIOD})
    assert r["gstr2b_uploaded"] is False
    assert D(r["heads"]["cgst"]["books_itc"]) == 900 and D(r["heads"]["sgst"]["books_itc"]) == 900
    assert r["heads"]["cgst"]["gstr2b_itc"] is None


def test_gst_settlement_books_payment_and_blocks_overclaim(env):
    _gst_setup(env)
    s = env.ok("GET", "acct@x.com", "/api/gstr2b/gst-settlement/suggestion", params={"period": PERIOD})
    assert D(s["output_due"]["cgst"]) == 9000 and D(s["suggested_itc_use"]["cgst"]) == 900 and D(s["suggested_cash"]) == 16200
    body = {"period": PERIOD, "payment_date": T, "reference": "CPIN123456", "out_cgst": "9000", "out_sgst": "9000", "itc_cgst": "900",
            "itc_sgst": "900", "cash_paid": "16200", "bank_account_id": env.bank_id}
    assert env.post("acct@x.com", "/api/gstr2b/gst-settlement", json={**body, "itc_cgst": "1000", "cash_paid": "16100"}).status_code == 422   # more ITC than held
    assert env.post("acct@x.com", "/api/gstr2b/gst-settlement", json={**body, "cash_paid": "100"}).status_code == 422                          # does not add up
    r = env.ok("POST", "acct@x.com", "/api/gstr2b/gst-settlement", status=201, json=body)
    again = env.ok("POST", "acct@x.com", "/api/gstr2b/gst-settlement", status=201, json=body)
    assert again["journal_id"] == r["journal_id"]                                                                                              # resend is harmless
    _approve_journal(env, r["journal_id"])
    after = env.ok("GET", "acct@x.com", "/api/gstr2b/gst-settlement/suggestion", params={"period": PERIOD})
    assert D(after["output_due"]["cgst"]) == 0 and D(after["itc_available"]["cgst"]) == 0


# ---------------------------------------------------------------- 3. Compliance
def _task(env, code, name, due, schedule, requires_payment=False):
    db = SessionLocal()
    o = ComplianceObligation(tenant_id=env.tenant_id, company_id=env.company_id, code=code, name=name, schedule=schedule,
                             owner_role="ACCOUNTS", requires_payment=requires_payment, applicable=True)
    db.add(o); db.flush()
    t = ComplianceTask(tenant_id=env.tenant_id, company_id=env.company_id, obligation_id=o.id, period_label="test", original_due_date=due, due_date=due)
    db.add(t); db.commit(); tid = t.id; db.close()
    return tid


def _linked(env, tid):
    return [t for t in env.ok("GET", "acct@x.com", "/api/compliance/tasks") if t["id"] == tid][0]["linked"]


def test_compliance_task_sees_tds_return_and_copies_the_token(env):
    due = date(2026, 7, 31)
    tid = _task(env, "TDS_RETURN_Q", "Quarterly TDS return", due, {"type": "FIXED", "dates": [[7, 31]]})
    assert _linked(env, tid)["status"] == "NOT_PREPARED"
    env.ok("POST", "acct@x.com", "/api/tds/returns", json={"fy_code": "2026-27", "quarter": "Q1", "status": "FILED", "token_number": "TOKEN-998", "filed_on": "2026-07-20"})
    link = _linked(env, tid)
    assert link["status"] == "FILED" and link["filing_reference"] == "TOKEN-998"
    t = env.ok("POST", "acct@x.com", f"/api/compliance/tasks/{tid}/use-linked")
    assert t["filing_reference"] == "TOKEN-998" and t["status"] == "NOT_STARTED"      # evidence copied, status still a person's call


def test_compliance_task_sees_tds_challan_and_unposted_warning(env):
    first = date.today().replace(day=1)
    tid = _task(env, "TDS_DEPOSIT", "TDS deposit", date.today(), {"type": "MONTHLY", "day": 7, "offset_months": 1}, requires_payment=True)
    assert _linked(env, tid)["status"] == "NO_CHALLAN"
    _challan(env, deposit_date=str(first))
    link = _linked(env, tid)
    assert link["status"] == "CHALLAN_FOUND" and "not posted" in link["detail"] and link["payment_reference"] == "1234567/00001"
    t = env.ok("POST", "acct@x.com", f"/api/compliance/tasks/{tid}/use-linked")
    assert t["payment_reference"] == "1234567/00001"


def test_use_linked_refuses_when_books_hold_nothing(env):
    tid = _task(env, "TDS_RETURN_Q", "Quarterly TDS return", date(2026, 7, 31), {"type": "FIXED", "dates": [[7, 31]]})
    assert env.post("acct@x.com", f"/api/compliance/tasks/{tid}/use-linked").status_code == 409


# ---------------------------------------------------------------- 4. Bank
def _import(env, csv_text):
    env.ok("POST", "acct@x.com", "/api/banking/statements/import", status=201, files={"file": ("s.csv", csv_text, "text/csv")}, data={"bank_account_id": env.bank_id})
    return env.ok("GET", "acct@x.com", "/api/banking/lines", params={"bank_account_id": env.bank_id})


def test_unmatched_bank_charge_gets_a_book_entry_then_matches(env):
    lines = _import(env, f"date,description,reference,withdrawal,deposit,balance\n{date.today():%d/%m/%Y},Bank fee,FEE1,250,,9750\n")
    line = lines[0]
    r = env.ok("POST", "acct@x.com", f"/api/banking/lines/{line['id']}/post", status=201, json={"kind": "BANK_CHARGES"})
    assert env.post("acct@x.com", f"/api/banking/lines/{line['id']}/post", json={"kind": "SUSPENSE"}).status_code == 409    # one live entry per line
    j = env.ok("GET", "acct@x.com", f"/api/ledger/journals/{r['journal_id']}")
    assert {l["account_code"]: (D(l["debit"]), D(l["credit"])) for l in j["lines"]} == {"6100": (250, 0), "1200": (0, 250)}
    _approve_journal(env, r["journal_id"])
    now = env.ok("GET", "acct@x.com", "/api/banking/lines", params={"bank_account_id": env.bank_id})[0]
    assert now["status"] == "SUGGESTED" and now["match_method"] == "POSTED"
    done = env.ok("POST", "appr@x.com", f"/api/banking/lines/{line['id']}/confirm")
    assert done["status"] == "MATCHED"


def test_unknown_receipt_goes_to_suspense_and_rejected_entry_can_be_redone(env):
    line = _import(env, f"date,description,reference,withdrawal,deposit,balance\n{date.today():%d/%m/%Y},NEFT unknown,UTR55,,5000,15000\n")[0]
    r = env.ok("POST", "acct@x.com", f"/api/banking/lines/{line['id']}/post", status=201, json={"kind": "SUSPENSE"})
    env.ok("POST", "appr@x.com", f"/api/ledger/journals/{r['journal_id']}/reject", json={"reason": "wrong account"})
    r2 = env.ok("POST", "acct@x.com", f"/api/banking/lines/{line['id']}/post", status=201, json={"kind": "ACCOUNT", "account_id": env.revenue_id})
    assert r2["journal_id"] != r["journal_id"]
    j = env.ok("GET", "acct@x.com", f"/api/ledger/journals/{r2['journal_id']}")
    assert {l["account_code"]: (D(l["debit"]), D(l["credit"])) for l in j["lines"]} == {"1200": (5000, 0), "4000": (0, 5000)}
    assert env.post("acct@x.com", f"/api/banking/lines/{line['id']}/post", json={"kind": "ACCOUNT"}).status_code in (404, 409, 422)


# ---------------------------------------------------------------- 5. AP payments
def test_legacy_payment_without_posting_is_flagged_then_cleared(env):
    vid = add_vendor(env, "Vendor", "27CCCCC0000C1Z5", pan="CCCCC0000C")
    bid = add_bill(env, vid, "B-PAY")
    post_bill(env, bid)
    p = env.ok("POST", "acct@x.com", f"/api/payables/bills/{bid}/payments", json={"amount": "5000", "payment_date": T, "reference": "UTR1"})
    assert p["posting_request_id"] is None and p["next_step"]
    unposted = env.ok("GET", "acct@x.com", "/api/payables-posting/unposted-payments")
    assert [u["payment_id"] for u in unposted] == [p["payment_id"]]
    ex = [e for e in env.ok("GET", "acct@x.com", "/api/governance/exceptions") if e["code"] == "VENDOR_PAYMENT_NOT_POSTED"]
    assert len(ex) == 1 and ex[0]["status"] == "OPEN"
    q = env.ok("POST", "acct@x.com", f"/api/payables-posting/payments/{p['payment_id']}", status=201, json={"bank_account_id": env.bank_id})
    assert env.ok("GET", "acct@x.com", "/api/payables-posting/unposted-payments") == []
    env.ok("POST", "appr@x.com", f"/api/payables-posting/{q['id']}/approve")
    ex = [e for e in env.ok("GET", "acct@x.com", "/api/governance/exceptions") if e["code"] == "VENDOR_PAYMENT_NOT_POSTED"]
    assert not ex or all(e["status"] == "RESOLVED" for e in ex)


def test_legacy_payment_with_bank_account_goes_straight_to_approval(env):
    vid = add_vendor(env, "Vendor2", "27DDDDD0000D1Z5", pan="DDDDD0000D")
    bid = add_bill(env, vid, "B-PAY2")
    post_bill(env, bid)
    p = env.ok("POST", "acct@x.com", f"/api/payables/bills/{bid}/payments", json={"amount": "5000", "payment_date": T, "bank_account_id": env.bank_id})
    assert p["posting_request_id"]
    assert env.ok("GET", "acct@x.com", "/api/payables-posting/unposted-payments") == []
    assert env.post("acct@x.com", f"/api/payables/bills/{bid}/payments", json={"amount": "1", "payment_date": T, "bank_account_id": env.expense_id}).status_code == 422


# ---------------------------------------------------------------- 7. Payroll
RUN = {"month": PAY_MONTH, "source_reference": "HR-RUN-MAY", "gross": "100000", "reimbursements": "5000", "employer_pf": "6000",
       "employer_esi": "1000", "net_pay": "83000", "pf_payable": "18000", "esi_payable": "1500", "pt": "200", "tds": "8000", "other_recoveries": "1300"}


def test_payroll_journal_from_hr_is_balanced_idempotent_and_needs_another_approver(env):
    r = env.ok("POST", "acct@x.com", "/api/payroll/journal", status=201, json=RUN)
    assert r["status"] == "PENDING_APPROVAL" and D(r["total"]) == 112000
    assert env.ok("POST", "acct@x.com", "/api/payroll/journal", status=201, json=RUN)["journal_id"] == r["journal_id"]
    assert env.post("acct@x.com", f"/api/ledger/journals/{r['journal_id']}/approve").status_code == 403         # maker cannot approve
    assert env.post("acct@x.com", "/api/payroll/journal", json={**RUN, "source_reference": "HR-RUN-X", "net_pay": "82000"}).status_code == 422
    assert env.post("audit@x.com", "/api/payroll/journal", json=RUN).status_code == 403
    j = env.ok("GET", "acct@x.com", f"/api/ledger/journals/{r['journal_id']}")
    assert j["source_type"] == "PAYROLL" and j["entry_date"] == f"{PAY_MONTH}-31"
    codes = {l["account_code"]: (D(l["debit"]), D(l["credit"])) for l in j["lines"]}
    assert codes["6300"] == (105000, 0) and codes["2320"] == (0, 83000) and codes["2321"] == (0, 18000) and codes["2324"] == (0, 8000)


def test_payroll_cost_centre_split_must_add_up(env):
    ok = {**RUN, "cost_centres": [{"cost_centre": "Sales", "amount": "60000"}, {"cost_centre": "Delivery", "amount": "45000"}]}
    r = env.ok("POST", "acct@x.com", "/api/payroll/journal", status=201, json=ok)
    j = env.ok("GET", "acct@x.com", f"/api/ledger/journals/{r['journal_id']}")
    assert sorted(l["cost_centre"] for l in j["lines"] if l["cost_centre"]) == ["Delivery", "Sales"]
    bad = {**RUN, "source_reference": "HR-RUN-2", "cost_centres": [{"cost_centre": "Sales", "amount": "1000"}]}
    assert env.post("acct@x.com", "/api/payroll/journal", json=bad).status_code == 422


def test_payroll_payments_are_capped_at_what_is_payable(env):
    r = env.ok("POST", "acct@x.com", "/api/payroll/journal", status=201, json={**RUN, "source_reference": "HR-RUN-JAN"})
    pay = {"payment_date": f"{NEXT}-01", "amount": "83000", "bank_account_id": env.bank_id, "reference": "BATCH-1"}
    assert env.post("acct@x.com", "/api/payroll/salary-payment", json=pay).status_code == 422                       # journal not approved yet
    _approve_journal(env, r["journal_id"])
    assert env.post("acct@x.com", "/api/payroll/salary-payment", json={**pay, "amount": "83001"}).status_code == 422
    s = env.ok("POST", "acct@x.com", "/api/payroll/salary-payment", status=201, json=pay)
    _approve_journal(env, s["journal_id"])
    assert D(env.ok("GET", "acct@x.com", "/api/payroll/summary", params={"as_of": f"{NEXT}-02"})["balances"]["SALARY"]["payable"]) == 0
    assert env.post("acct@x.com", "/api/payroll/statutory-payment", json={"head": "PF", "payment_date": f"{NEXT}-10", "amount": "18001",
                    "bank_account_id": env.bank_id, "reference": "TRRN1"}).status_code == 422
    sp = env.ok("POST", "acct@x.com", "/api/payroll/statutory-payment", status=201, json={"head": "PF", "payment_date": f"{NEXT}-10", "amount": "18000",
                "interest": "100", "bank_account_id": env.bank_id, "reference": "TRRN1"})
    _approve_journal(env, sp["journal_id"])
    bal = env.ok("GET", "acct@x.com", "/api/payroll/summary", params={"as_of": f"{NEXT}-11"})["balances"]
    assert D(bal["PF"]["payable"]) == 0 and D(bal["ESI"]["payable"]) == 1500


def test_epf_task_sees_statutory_payment(env):
    r = env.ok("POST", "acct@x.com", "/api/payroll/journal", status=201, json={**RUN, "source_reference": "HR-RUN-JAN"})
    _approve_journal(env, r["journal_id"])
    sp = env.ok("POST", "acct@x.com", "/api/payroll/statutory-payment", status=201, json={"head": "PF", "payment_date": f"{NEXT}-12", "amount": "18000",
                "bank_account_id": env.bank_id, "reference": "TRRN-EPF"})
    _approve_journal(env, sp["journal_id"])
    tid = _task(env, "EPF", "EPF remittance", date(FY0, 6, 15), {"type": "MONTHLY", "day": 15, "offset_months": 1}, requires_payment=True)
    link = _linked(env, tid)
    assert link["status"] == "PAYMENT_BOOKED" and link["payment_reference"] == "TRRN-EPF"


def test_new_roles_do_not_make_existing_companies_not_ready(env):
    ready = env.ok("GET", "admin@x.com", "/api/foundation/readiness")
    assert not [m for m in ready["missing"] if m.startswith("account_role.")]
    assert {"SALARY_PAYABLE", "STATUTORY_PENALTY", "PF_PAYABLE"} <= set(_roles(env))
