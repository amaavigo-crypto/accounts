"""Contracts, recurring billing, forex, GSTR-2B, TDS, budgets and e-invoice (IRP, mock)."""
import hashlib
import json
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.core.config import settings
from app.database import SessionLocal
from app.modules.client_management.models import Client, ClientBillingProfile
from app.modules.einvoice import provider as irp
from app.modules.vendor_management.models import Vendor
from tests.conftest import D, issue_invoice, make_client

TODAY = date.today()


def fy_of(d):
    y = d.year if d.month >= 4 else d.year - 1
    return f"{y}-{str(y + 1)[-2:]}"


def quarter_of(d):
    return {4: "Q1", 5: "Q1", 6: "Q1", 7: "Q2", 8: "Q2", 9: "Q2", 10: "Q3", 11: "Q3", 12: "Q3", 1: "Q4", 2: "Q4", 3: "Q4"}[d.month]


@pytest.fixture(autouse=True)
def _clean_irp():
    irp.MOCK_STORE.clear()
    yield
    irp.MOCK_STORE.clear()


def add_vendor(env, name, gstin, pan=None):
    db = SessionLocal()
    v = Vendor(tenant_id=env.tenant_id, company_id=env.company_id, name=name, gstin=gstin, pan=pan)
    db.add(v); db.commit(); vid = v.id; db.close()
    return vid


def add_bill(env, vid, number, subtotal="10000", tax="1800", d=None):
    b = env.ok("POST", "acct@x.com", "/api/payables/bills", json={"vendor_id": vid, "bill_number": number, "bill_date": str(d or TODAY),
               "due_date": str(d or TODAY), "subtotal": subtotal, "tax_amount": tax})
    return b.get("id") or b.get("bill_id")


def post_bill(env, bid, account=None, tds=None, section=None):
    body = {"expense_account_id": account or env.expense_id, "cgst": "900", "sgst": "900"}
    if tds:
        body.update(tds_amount=tds, tds_section=section)
    req = env.ok("POST", "acct@x.com", f"/api/payables-posting/bills/{bid}", status=201, json=body)
    return env.ok("POST", "appr@x.com", f"/api/payables-posting/{req['id']}/approve")


def journal_by_code(env, jid):
    j = env.ok("GET", "acct@x.com", f"/api/ledger/journals/{jid}")
    return {l["account_code"]: (D(l["debit"]), D(l["credit"])) for l in j["lines"]}


# ---------------- contracts ----------------

def contract_body(env, **kw):
    body = {"client_id": env.client_id, "title": "AI automation retainer", "start_date": str(TODAY - timedelta(days=5)),
            "end_date": str(TODAY + timedelta(days=200)),
            "milestones": [{"description": "Kick-off", "service_item_id": env.service_id, "unit_price": "40000", "bill_on": str(TODAY)},
                           {"description": "Go-live", "service_item_id": env.service_id, "unit_price": "60000", "bill_on": str(TODAY + timedelta(days=30))}]}
    body.update(kw)
    return body


def test_contract_lifecycle_and_idempotent_billing(env):
    c = env.ok("POST", "acct@x.com", "/api/contracts", status=201, json=contract_body(env, value_cap="100000"))
    assert c["status"] == "DRAFT" and D(c["planned_value"]) == D(100000) and c["contract_no"] != "PENDING"
    assert env.post("acct@x.com", f"/api/contracts/{c['id']}/milestones/{c['milestones'][0]['id']}/bill", json={}).status_code == 409  # not active yet
    assert env.post("acct@x.com", f"/api/contracts/{c['id']}/activate").status_code == 403                                           # role
    env.tokens["maker"] = env.tokens["appr@x.com"]
    own = env.ok("POST", "appr@x.com", "/api/contracts", status=201, json=contract_body(env, title="Own"))
    assert env.post("appr@x.com", f"/api/contracts/{own['id']}/activate").status_code == 403                                         # maker-checker
    env.ok("POST", "appr@x.com", f"/api/contracts/{c['id']}/activate")
    m1, m2 = c["milestones"]
    r1 = env.ok("POST", "acct@x.com", f"/api/contracts/{c['id']}/milestones/{m1['id']}/bill", json={})
    r1b = env.ok("POST", "acct@x.com", f"/api/contracts/{c['id']}/milestones/{m1['id']}/bill", json={})
    assert r1["tax_invoice_id"] == r1b["tax_invoice_id"]                                                                            # one milestone, one invoice
    inv = env.ok("GET", "acct@x.com", f"/api/tax-invoices/{r1['tax_invoice_id']}")
    assert inv["status"] == "DRAFT" and D(inv["taxable_total"]) == D(40000) and D(inv["cgst_total"]) == D(3600)
    assert r1["contract"]["status"] == "ACTIVE" and D(r1["contract"]["billed_value"]) == D(40000)
    done = env.ok("POST", "acct@x.com", f"/api/contracts/{c['id']}/milestones/{m2['id']}/bill", json={})
    assert done["contract"]["status"] == "COMPLETED" and D(done["contract"]["planned_value"]) == 0


def test_contract_cap_period_and_terminate(env):
    r = env.post("acct@x.com", "/api/contracts", json=contract_body(env, value_cap="90000"))
    assert r.status_code == 422 and "cap" in r.text
    bad = contract_body(env); bad["milestones"][0]["bill_on"] = str(TODAY - timedelta(days=400))
    assert env.post("acct@x.com", "/api/contracts", json=bad).status_code == 422
    c = env.ok("POST", "acct@x.com", "/api/contracts", status=201, json=contract_body(env))
    t = env.ok("POST", "appr@x.com", f"/api/contracts/{c['id']}/terminate", json={"reason": "Client cancelled"})
    assert t["status"] == "TERMINATED" and all(m["status"] == "CANCELLED" for m in t["milestones"])


def test_order_gets_own_number_series(env):
    o = env.ok("POST", "acct@x.com", "/api/contracts", status=201, json=contract_body(env, kind="ORDER"))
    assert "ORD" in o["contract_no"]


# ---------------- recurring billing ----------------

def plan_body(env, **kw):
    body = {"client_id": env.client_id, "name": "Monthly retainer", "frequency": "MONTHLY", "day_of_month": 1,
            "start_date": "2026-10-01", "lines": [{"service_item_id": env.service_id, "unit_price": "25000"}]}
    body.update(kw)
    return body


def test_recurring_creates_each_cycle_once(env):
    p = env.ok("POST", "acct@x.com", "/api/recurring", status=201, json=plan_body(env))
    assert p["next_run_date"] == "2026-10-01"
    res = env.ok("POST", "acct@x.com", "/api/recurring/run-due", params={"as_of": "2026-12-15"})["results"]
    assert [r["run_date"] for r in res] == ["2026-10-01", "2026-11-01", "2026-12-01"]
    again = env.ok("POST", "acct@x.com", "/api/recurring/run-due", params={"as_of": "2026-12-15"})["results"]
    assert again == []
    plan = env.ok("GET", "acct@x.com", "/api/recurring")[0]
    assert plan["next_run_date"] == "2027-01-01" and plan["runs"] == 3
    invs = [i for i in env.ok("GET", "acct@x.com", "/api/tax-invoices") if i["billing_event_key"].startswith(f"REC-{p['id']}-")]
    assert len(invs) == 3 and all(i["status"] == "DRAFT" and D(i["taxable_total"]) == D(25000) for i in invs)


def test_recurring_pause_end_and_failure_is_reported(env):
    p = env.ok("POST", "acct@x.com", "/api/recurring", status=201, json=plan_body(env, end_date="2026-11-30"))
    env.ok("POST", "acct@x.com", f"/api/recurring/{p['id']}/pause")
    assert env.ok("POST", "acct@x.com", "/api/recurring/run-due", params={"as_of": "2026-12-15"})["results"] == []
    env.ok("POST", "acct@x.com", f"/api/recurring/{p['id']}/resume")
    res = env.ok("POST", "acct@x.com", "/api/recurring/run-due", params={"as_of": "2026-12-15"})["results"]
    assert [r["run_date"] for r in res] == ["2026-10-01", "2026-11-01"]
    assert env.ok("GET", "acct@x.com", "/api/recurring")[0]["status"] == "ENDED"
    # a client who is not ACTIVE: nothing is billed, the plan does not advance, a finance exception is raised
    db = SessionLocal(); db.query(Client).filter(Client.id == env.client_id).update({"status": "ONBOARDING"}); db.commit(); db.close()
    p2 = env.ok("POST", "acct@x.com", "/api/recurring", status=201, json=plan_body(env, name="Second", start_date="2026-12-01"))
    res = env.ok("POST", "acct@x.com", "/api/recurring/run-due", params={"as_of": "2026-12-15"})["results"]
    assert res and "error" in res[0]
    plan = next(x for x in env.ok("GET", "acct@x.com", "/api/recurring") if x["id"] == p2["id"])
    assert plan["next_run_date"] == "2026-12-01" and plan["last_error"]
    assert any(e["code"] == "RECURRING_BILLING_FAILED" for e in env.ok("GET", "acct@x.com", "/api/governance/exceptions"))


# ---------------- forex ----------------

def usd_invoice(env, key="FX-1", price="10000"):
    cid = make_client(env.tenant_id, env.company_id, "UK Corp", country="UK", export_classification="EXPORT_OF_SERVICE")
    env.ok("PATCH", "admin@x.com", "/api/foundation/company", json={"lut_number": "AD270000001", "lut_valid_from": "2020-04-01", "lut_valid_to": "2099-03-31"})
    return issue_invoice(env, client_id=cid, price=price, key=key, currency="USD", rate="85")


def remit(env, inv, usd, inr, charges="0", ref="UTR-1", key="rem-1", **kw):
    return env.ok("POST", "acct@x.com", "/api/forex/remittances", status=201, json={
        "ar_invoice_id": inv["ar_invoice_id"], "receipt_date": str(TODAY), "bank_account_id": env.bank_id, "bank_reference": ref,
        "foreign_amount": usd, "inr_received": inr, "bank_charges": charges, "idempotency_key": key, **kw})


def test_inr_receipt_still_blocked_for_foreign_invoice(env):
    inv = usd_invoice(env)
    r = env.post("acct@x.com", "/api/receipts", json={"client_id": inv["client_id"], "receipt_date": str(TODAY), "bank_account_id": env.bank_id,
                 "bank_reference": "UTR-X", "amount_received": "1000", "allocations": [{"ar_invoice_id": inv["ar_invoice_id"], "amount": "1000"}],
                 "idempotency_key": "k-x"})
    assert r.status_code == 422 and "foreign remittance" in r.text


def test_remittance_realised_gain_then_final_loss_clears_receivable(env):
    inv = usd_invoice(env)                                    # USD 10,000 booked at 85 = INR 850,000
    r1 = remit(env, inv, "4000", "342000")                    # settles 340,000 of book value for 342,000 -> gain 2,000
    assert D(r1["book_value"]) == D(340000) and D(r1["fx_difference"]) == D(2000) and D(r1["effective_rate"]) == D("85.5")
    assert env.post("acct@x.com", f"/api/forex/remittances/{r1['id']}/approve").status_code == 403          # maker-checker
    a1 = env.ok("POST", "appr@x.com", f"/api/forex/remittances/{r1['id']}/approve")
    by = journal_by_code(env, a1["journal_id"])
    assert by["1200"] == (D(342000), 0) and by["1100"] == (0, D(340000)) and by["4900"] == (0, D(2000))
    assert any(e["code"] == "FIRC_PENDING" for e in env.ok("GET", "acct@x.com", "/api/governance/exceptions"))
    env.ok("POST", "acct@x.com", f"/api/forex/remittances/{r1['id']}/firc", json={"firc_number": "FIRC123", "firc_date": str(TODAY)})
    # final settlement: remaining USD 6,000 carrying 510,000; bank gives 503,500 + 500 charges -> loss 6,000
    r2 = remit(env, inv, "6000", "503500", charges="500", ref="UTR-2", key="rem-2")
    assert D(r2["book_value"]) == D(510000) and D(r2["fx_difference"]) == D(-6000)
    a2 = env.ok("POST", "appr@x.com", f"/api/forex/remittances/{r2['id']}/approve")
    by2 = journal_by_code(env, a2["journal_id"])
    assert by2["1200"] == (D(503500), 0) and by2["6100"] == (D(500), 0) and by2["1100"] == (0, D(510000)) and by2["6200"] == (D(6000), 0)
    assert env.ok("GET", "acct@x.com", "/api/forex/open-invoices") == []
    over = env.post("acct@x.com", "/api/forex/remittances", json={"ar_invoice_id": inv["ar_invoice_id"], "receipt_date": str(TODAY), "bank_account_id": env.bank_id,
                    "bank_reference": "UTR-3", "foreign_amount": "1", "inr_received": "85", "idempotency_key": "rem-3"})
    assert over.status_code == 422


def test_remittance_duplicate_reference_and_idempotency(env):
    inv = usd_invoice(env)
    a = remit(env, inv, "1000", "85000")
    assert remit(env, inv, "1000", "85000")["id"] == a["id"]                                              # same key -> same record
    r = env.post("acct@x.com", "/api/forex/remittances", json={"ar_invoice_id": inv["ar_invoice_id"], "receipt_date": str(TODAY), "bank_account_id": env.bank_id,
                 "bank_reference": "UTR-1", "foreign_amount": "500", "inr_received": "42500", "idempotency_key": "other"})
    assert r.status_code == 409


def test_revaluation_is_report_only_and_lut_check(env):
    inv = usd_invoice(env)
    before = env.ok("GET", "acct@x.com", "/api/ledger/journals")
    r = env.ok("GET", "acct@x.com", "/api/forex/revaluation", params={"as_of": str(TODAY)})
    assert r["rows"][0]["unrealised"] is None and "No USD rate" in r["rows"][0]["note"]
    env.ok("POST", "acct@x.com", "/api/forex/rates", status=201, json={"currency": "USD", "rate_date": str(TODAY), "rate": "86", "source": "bank"})
    r = env.ok("GET", "acct@x.com", "/api/forex/revaluation", params={"as_of": str(TODAY)})
    assert D(r["rows"][0]["unrealised"]) == D(10000) and D(r["total_unrealised"]) == D(10000)         # 10,000 USD x (86-85)
    assert env.ok("GET", "acct@x.com", "/api/ledger/journals") == before                                 # nothing posted
    assert env.ok("GET", "acct@x.com", "/api/forex/lut-check")["problems"] == []
    env.ok("PATCH", "admin@x.com", "/api/foundation/company", json={"lut_valid_to": str(TODAY - timedelta(days=1))})
    assert len(env.ok("GET", "acct@x.com", "/api/forex/lut-check")["problems"]) == 1


def test_recurring_foreign_currency_needs_rate(env):
    cid = make_client(env.tenant_id, env.company_id, "UK Corp", country="UK", export_classification="EXPORT_OF_SERVICE")
    env.ok("PATCH", "admin@x.com", "/api/foundation/company", json={"lut_number": "AD1", "lut_valid_from": "2020-04-01", "lut_valid_to": "2099-03-31"})
    env.ok("POST", "acct@x.com", "/api/recurring", status=201, json=plan_body(env, client_id=cid, currency="USD", start_date="2026-12-01"))
    assert "error" in env.ok("POST", "acct@x.com", "/api/recurring/run-due", params={"as_of": "2026-12-15"})["results"][0]
    env.ok("POST", "acct@x.com", "/api/forex/rates", status=201, json={"currency": "USD", "rate_date": "2026-12-01", "rate": "84.5"})
    res = env.ok("POST", "acct@x.com", "/api/recurring/run-due", params={"as_of": "2026-12-15"})["results"]
    inv = env.ok("GET", "acct@x.com", f"/api/tax-invoices/{res[0]['tax_invoice_id']}")
    assert inv["currency"] == "USD" and D(inv["exchange_rate"]) == D("84.5")


# ---------------- GSTR-2B ----------------

VG = "27AAACV1234A1Z1"


def two_b(env, rows, rtnprd=None, gstin="27ABCDE1234F1Z5"):
    rtnprd = rtnprd or f"{TODAY.month:02d}{TODAY.year}"
    inv = [{"inum": n, "dt": TODAY.strftime("%d-%m-%Y"), "val": float(tx + cg + sg), "txval": float(tx), "cgst": float(cg), "sgst": float(sg),
            "igst": 0, "cess": 0, "itcavl": "Y", "rev": "N"} for n, tx, cg, sg in rows]
    return json.dumps({"data": {"gstin": gstin, "rtnprd": rtnprd, "docdata": {"b2b": [{"ctin": VG, "trdnm": "Cloud Co", "inv": inv}]}}}).encode()


def upload_2b(env, raw, who="acct@x.com"):
    return env.c.post("/api/gstr2b/upload", params={"tenant_id": env.tenant_id, "company_id": env.company_id},
                      headers={"Authorization": f"Bearer {env.tokens[who]}"}, files={"file": ("gstr2b.json", raw, "application/json")})


def test_gstr2b_matches_mismatches_missing_and_itc_at_risk(env):
    vid = add_vendor(env, "Cloud Co", VG)
    add_bill(env, vid, "INV-0042", "10000", "1800")           # will match INV0042 despite different punctuation / zeros
    add_bill(env, vid, "CC-77", "5000", "900")                # same number, wrong amount in 2B
    add_bill(env, vid, "CC-LATE", "2000", "360")              # supplier never reported it
    raw = two_b(env, [("INV0042", 10000, 900, 900), ("CC-77", 5200, 468, 468), ("GHOST-1", 3000, 270, 270)])
    r = upload_2b(env, raw)
    assert r.status_code == 201, r.text
    imp = env.ok("GET", "acct@x.com", f"/api/gstr2b/imports/{r.json()['id']}")
    st = {x["doc_no"]: x for x in imp["rows"]}
    assert st["INV0042"]["match_status"] == "MATCHED" and st["INV0042"]["vendor_bill_id"]
    assert st["CC-77"]["match_status"] == "AMOUNT_MISMATCH" and "Books" in st["CC-77"]["note"]
    assert st["GHOST-1"]["match_status"] == "MISSING_IN_BOOKS"
    assert D(imp["summary"]["itc_in_2b"]) == D(1800 + 936 + 540) and D(imp["summary"]["itc_matched"]) == D(1800)
    risk = env.ok("GET", "acct@x.com", f"/api/gstr2b/imports/{imp['id']}/books-not-in-2b")
    assert [x["bill_number"] for x in risk["rows"]] == ["CC-LATE"] and D(risk["itc_at_risk"]) == D(360)
    assert any(e["code"].startswith("GSTR2B_REVIEW_") for e in env.ok("GET", "acct@x.com", "/api/governance/exceptions"))
    # resolve a row; manual link survives a re-match
    ghost = st["GHOST-1"]
    env.ok("POST", "acct@x.com", f"/api/gstr2b/rows/{ghost['id']}/resolve", json={"resolution": "DISPUTED", "note": "asked vendor"})
    late = next(x for x in risk["rows"])
    env.ok("POST", "acct@x.com", f"/api/gstr2b/rows/{ghost['id']}/link", json={"vendor_bill_id": late["vendor_bill_id"]})
    env.ok("POST", "acct@x.com", f"/api/gstr2b/imports/{imp['id']}/rematch")
    again = {x["doc_no"]: x for x in env.ok("GET", "acct@x.com", f"/api/gstr2b/imports/{imp['id']}")["rows"]}
    assert again["GHOST-1"]["match_status"] == "MATCHED" and again["GHOST-1"]["resolution"] == "DISPUTED"


def test_gstr2b_probable_match_on_amounts_when_number_differs(env):
    vid = add_vendor(env, "Cloud Co", VG)
    add_bill(env, vid, "OLD-NUMBER", "8000", "1440")
    r = upload_2b(env, two_b(env, [("NEW-NUMBER", 8000, 720, 720)]))
    row = env.ok("GET", "acct@x.com", f"/api/gstr2b/imports/{r.json()['id']}")["rows"][0]
    assert row["match_status"] == "PROBABLE" and "OLD-NUMBER" in row["note"]


def test_gstr2b_rejects_bad_wrong_company_duplicate_and_auditor(env):
    assert upload_2b(env, b"not json").status_code == 422
    assert upload_2b(env, json.dumps({"hello": 1}).encode()).status_code == 422
    assert upload_2b(env, two_b(env, [("A-1", 100, 9, 9)], gstin="29ABCDE1234F1Z5")).status_code == 422
    raw = two_b(env, [("A-1", 100, 9, 9)])
    assert upload_2b(env, raw).status_code == 201
    assert upload_2b(env, raw).status_code == 409
    assert upload_2b(env, two_b(env, [("A-2", 100, 9, 9)]), who="audit@x.com").status_code == 403
    imps = env.ok("GET", "acct@x.com", "/api/gstr2b/imports")
    assert len(imps) == 1
    # a corrected file for the same month supersedes the old one
    assert upload_2b(env, two_b(env, [("A-2", 100, 9, 9)])).status_code == 201
    st = sorted(i["status"] for i in env.ok("GET", "acct@x.com", "/api/gstr2b/imports"))
    assert st == ["ACTIVE", "SUPERSEDED"]


# ---------------- TDS ----------------

def test_tds_summary_challan_export_and_return(env):
    vid = add_vendor(env, "Pro Fees Co", VG, pan="AAACP1234Q")
    nopan = add_vendor(env, "No Pan Co", "27AAACN1234A1Z1")
    post_bill(env, add_bill(env, vid, "PF-1", "10000", "1800"), tds="1000", section="194J")
    post_bill(env, add_bill(env, nopan, "NP-1", "10000", "1800"), tds="1000", section="194J")
    fy, q = fy_of(TODAY), quarter_of(TODAY)
    ded = env.ok("GET", "acct@x.com", "/api/tds/deductions", params={"fy": fy, "quarter": q})
    assert len(ded) == 2 and sum(D(d["tds"]) for d in ded) == D(2000)
    flagged = [d for d in ded if d["issues"]]
    assert len(flagged) == 1 and flagged[0]["deductee_name"] == "No Pan Co" and "206AA" in flagged[0]["issues"][0]
    qs = {x["quarter"]: x for x in env.ok("GET", "acct@x.com", "/api/tds/summary", params={"fy": fy})["quarters"]}
    assert D(qs[q]["deducted"]) == D(2000) and D(qs[q]["unpaid"]) == D(2000) and qs[q]["pan_issues"] == 1
    # cannot mark FILED until the money is deposited and a token is given
    assert env.post("acct@x.com", "/api/tds/returns", json={"fy_code": fy, "quarter": q, "status": "FILED"}).status_code == 422
    assert env.post("acct@x.com", "/api/tds/returns", json={"fy_code": fy, "quarter": q, "status": "FILED", "token_number": "T1", "filed_on": str(TODAY)}).status_code == 422
    ch = {"fy_code": fy, "quarter": q, "section": "194J", "bsr_code": "0510308", "challan_serial": "00123", "deposit_date": str(TODAY), "tax_amount": "2000"}
    env.ok("POST", "acct@x.com", "/api/tds/challans", status=201, json=ch)
    assert env.post("acct@x.com", "/api/tds/challans", json=ch).status_code == 409
    assert env.post("acct@x.com", "/api/tds/challans", json={**ch, "bsr_code": "12"}).status_code == 422
    qs = {x["quarter"]: x for x in env.ok("GET", "acct@x.com", "/api/tds/summary", params={"fy": fy})["quarters"]}
    assert D(qs[q]["unpaid"]) == 0
    csv_text = env.get("acct@x.com", "/api/tds/export", params={"fy": fy, "quarter": q}).text
    assert "AAACP1234Q" in csv_text and "PANNOTAVBL" in csv_text and "194J" in csv_text
    done = env.ok("POST", "acct@x.com", "/api/tds/returns", json={"fy_code": fy, "quarter": q, "status": "FILED", "token_number": "T1", "filed_on": str(TODAY)})
    assert done["status"] == "FILED" and D(done["deposited_total"]) == D(2000)
    assert env.post("acct@x.com", "/api/tds/returns", json={"fy_code": fy, "quarter": q, "status": "FILED", "token_number": "T2", "filed_on": str(TODAY)}).status_code == 409


def test_tds_deposit_due_dates_and_quarters():
    from app.modules.tds.routes import deposit_due, quarter_range, filing_due
    assert deposit_due(date(2026, 12, 20)) == date(2027, 1, 7) and deposit_due(date(2027, 3, 10)) == date(2027, 4, 30)
    assert quarter_range("2026-27", "Q4") == (date(2027, 1, 1), date(2027, 3, 31))
    assert filing_due("2026-27", "Q3") == date(2027, 1, 31) and filing_due("2026-27", "Q4") == date(2027, 5, 31)


# ---------------- budgets ----------------

def test_budget_vs_actual_alert_and_maker_checker(env):
    fy = fy_of(TODAY)
    b = env.ok("POST", "acct@x.com", "/api/budgets", status=201, json={"fy_code": fy, "name": "FY budget", "lines": [{"account_id": env.expense_id, "annual_amount": "12000"}]})
    assert D(b["total"]) == D(12000) and b["status"] == "DRAFT"
    assert env.post("acct@x.com", f"/api/budgets/{b['id']}/approve").status_code == 403
    env.ok("POST", "appr@x.com", f"/api/budgets/{b['id']}/approve")
    post_bill(env, add_bill(env, add_vendor(env, "Spend Co", VG), "SP-1", "15000", "1800"))
    res = env.ok("GET", "acct@x.com", f"/api/budgets/{b['id']}/vs-actual", params={"month": str(TODAY)})
    row = res["rows"][0]
    assert D(row["actual_ytd"]) == D(15000) and row["flag"] == "OVER" and D(row["variance_ytd"]) < 0
    assert env.ok("POST", "acct@x.com", f"/api/budgets/{b['id']}/check", params={"month": str(TODAY)})["over_budget_lines"] == 1
    assert env.ok("POST", "acct@x.com", f"/api/budgets/{b['id']}/check", params={"month": str(TODAY)})["over_budget_lines"] == 1   # exception de-duplicated, not stacked
    over = [e for e in env.ok("GET", "acct@x.com", "/api/governance/exceptions") if e["code"].startswith("BUDGET_OVER_")]
    assert len(over) == 1


def test_budget_validation_and_supersede(env):
    fy = fy_of(TODAY)
    bad = env.post("acct@x.com", "/api/budgets", json={"fy_code": fy, "name": "x", "lines": [{"account_id": env.bank_id, "annual_amount": "100"}]})
    assert bad.status_code == 422                                                      # bank is not an income/expense account
    assert env.post("acct@x.com", "/api/budgets", json={"fy_code": "2026-29", "name": "x", "lines": [{"account_id": env.expense_id, "annual_amount": "1"}]}).status_code == 422
    first = env.ok("POST", "acct@x.com", "/api/budgets", status=201, json={"fy_code": fy, "name": "v1", "lines": [{"account_id": env.expense_id, "annual_amount": "1000"}]})
    env.ok("POST", "appr@x.com", f"/api/budgets/{first['id']}/approve")
    second = env.ok("POST", "acct@x.com", "/api/budgets", status=201, json={"fy_code": fy, "name": "v2", "lines": [{"account_id": env.expense_id, "annual_amount": "2000"}]})
    env.ok("POST", "appr@x.com", f"/api/budgets/{second['id']}/approve")
    assert {x["name"]: x["status"] for x in env.ok("GET", "acct@x.com", "/api/budgets")} == {"v1": "SUPERSEDED", "v2": "APPROVED"}


# ---------------- e-invoice (IRP) ----------------

def einvoice_ready(env, mode="MOCK", monkeypatch=None):
    monkeypatch.setattr(settings, "IRP_MODE", mode)
    env.ok("PATCH", "admin@x.com", "/api/foundation/company", json={"einvoice_applicable": True, "city": "Mumbai", "pincode": "400001",
                                                                   "registered_address": "1 Marine Lines, Mumbai"})
    db = SessionLocal()
    db.query(ClientBillingProfile).filter(ClientBillingProfile.client_id == env.client_id).update({"city": "Mumbai", "postal_code": "400020"})
    db.commit(); db.close()


def approved_invoice(env, key):
    inv = env.ok("POST", "acct@x.com", "/api/tax-invoices", status=201, json={"client_id": env.client_id, "billing_event_key": key, "invoice_date": str(TODAY),
                 "lines": [{"service_item_id": env.service_id, "quantity": 1, "unit_price": 10000}]})
    env.ok("POST", "acct@x.com", f"/api/tax-invoices/{inv['id']}/submit")
    env.ok("POST", "appr@x.com", f"/api/tax-invoices/{inv['id']}/approve")
    return inv["id"]


def test_einvoice_payload_problems_then_generate_then_issue(env, monkeypatch):
    monkeypatch.setattr(settings, "IRP_MODE", "MOCK")
    env.ok("PATCH", "admin@x.com", "/api/foundation/company", json={"einvoice_applicable": True})
    iid = approved_invoice(env, "EI-A")
    pv = env.ok("GET", "acct@x.com", f"/api/einvoice/{iid}/payload")
    assert any("PIN" in p for p in pv["problems"]) and any("city" in p.lower() for p in pv["problems"])
    r = env.post("acct@x.com", f"/api/einvoice/{iid}/generate")
    assert r.status_code == 422 and "Fix before sending" in r.text
    einvoice_ready(env, monkeypatch=monkeypatch)
    out = env.ok("POST", "acct@x.com", f"/api/einvoice/{iid}/generate")
    assert out["mode"] == "MOCK" and len(out["irn"]) == 64 and len(out["invoice_number"]) <= 16
    co = env.ok("GET", "acct@x.com", "/api/foundation/company")
    fy = fy_of(TODAY)
    assert out["irn"] == hashlib.sha256(f"{co['gstin']}{fy}INV{out['invoice_number']}".encode()).hexdigest()
    assert env.post("acct@x.com", f"/api/einvoice/{iid}/generate").status_code == 409
    issued = env.ok("POST", "acct@x.com", f"/api/tax-invoices/{iid}/issue")
    assert issued["status"] == "ISSUED" and issued["invoice_number"] == out["invoice_number"] and issued["irn"] == out["irn"]
    attempts = env.ok("GET", "acct@x.com", f"/api/einvoice/{iid}/attempts")
    assert attempts[0]["status"] == "OK"


def test_einvoice_payload_values_match_invoice(env, monkeypatch):
    einvoice_ready(env, monkeypatch=monkeypatch)
    iid = approved_invoice(env, "EI-B")
    env.ok("POST", "acct@x.com", f"/api/einvoice/{iid}/generate")
    p = env.ok("GET", "acct@x.com", f"/api/einvoice/{iid}/payload")
    assert p["problems"] == []
    pl = p["payload"]
    assert pl["Version"] == "1.1" and pl["TranDtls"]["SupTyp"] == "B2B"
    assert pl["BuyerDtls"]["Gstin"] == "27AAACA1234A1Z1" and pl["BuyerDtls"]["Pin"] == 400020 and pl["SellerDtls"]["Pin"] == 400001
    v = pl["ValDtls"]
    assert v["AssVal"] == 10000 and v["CgstVal"] == 900 and v["SgstVal"] == 900 and v["TotInvVal"] == 11800 and v["RndOffAmt"] == 0
    it = pl["ItemList"][0]
    assert it["HsnCd"] == "998314" and it["GstRt"] == 18 and it["IsServc"] == "Y" and it["TotItemVal"] == 11800


def test_einvoice_cancel_rules(env, monkeypatch):
    einvoice_ready(env, monkeypatch=monkeypatch)
    iid = approved_invoice(env, "EI-C")
    env.ok("POST", "acct@x.com", f"/api/einvoice/{iid}/generate")
    body = {"reason_code": "2", "remark": "Wrong amount"}
    assert env.post("acct@x.com", f"/api/einvoice/{iid}/cancel", json=body).status_code == 403          # needs a reviewer/approver
    assert env.post("appr@x.com", f"/api/einvoice/{iid}/cancel", json={"reason_code": "9", "remark": "x"}).status_code == 422
    out = env.ok("POST", "appr@x.com", f"/api/einvoice/{iid}/cancel", json=body)
    assert out["status"] == "CANCELLED"
    assert env.post("acct@x.com", f"/api/tax-invoices/{iid}/issue").status_code == 409


def test_einvoice_off_and_mock_refused_in_production(env, monkeypatch):
    einvoice_ready(env, mode="OFF", monkeypatch=monkeypatch)
    iid = approved_invoice(env, "EI-D")
    r = env.post("acct@x.com", f"/api/einvoice/{iid}/generate")
    assert r.status_code == 422 and "switched off" in r.text
    assert env.ok("GET", "acct@x.com", "/api/einvoice/status")["configured"] is False
    monkeypatch.setattr(settings, "IRP_MODE", "MOCK")
    monkeypatch.setattr(settings, "APP_ENV", "production")
    r = env.post("acct@x.com", f"/api/einvoice/{iid}/generate")
    assert r.status_code == 422 and "production" in r.text
    # manual IRN still works as before
    env.ok("POST", "acct@x.com", f"/api/tax-invoices/{iid}/irn", json={"irn": "b" * 64, "ack_no": "1", "ack_date": "2026-12-01T10:00:00"})
    assert env.ok("GET", "acct@x.com", f"/api/tax-invoices/{iid}")["irn_mode"] == "MANUAL"


class FlakyIrp:
    """Registers the invoice but loses the answer the first time (timeout)."""
    mode = "LIVE"
    def __init__(self): self.store, self.calls = {}, 0
    def generate(self, payload, fy):
        self.calls += 1
        irn = irp.compute_irn(payload["SellerDtls"]["Gstin"], fy, "INV", payload["DocDtls"]["No"])
        self.store[irn] = {"Irn": irn, "AckNo": "123456789012345", "AckDt": "2026-12-16 10:00:00", "SignedQRCode": "qr"}
        if self.calls == 1:
            raise irp.IrpError("NETWORK", "timed out", uncertain=True)
        raise AssertionError("must reconcile with lookup, not send again")
    def lookup(self, gstin, fy, typ, no): return self.store.get(irp.compute_irn(gstin, fy, typ, no))


def test_einvoice_timeout_is_reconciled_not_duplicated(env, monkeypatch):
    einvoice_ready(env, monkeypatch=monkeypatch)
    fake = FlakyIrp()
    import app.modules.einvoice.routes as er
    monkeypatch.setattr(er, "get_provider", lambda: fake)
    iid = approved_invoice(env, "EI-E")
    r = env.post("acct@x.com", f"/api/einvoice/{iid}/generate")
    assert r.status_code == 502 and "may or may not" in r.text
    assert env.ok("GET", "acct@x.com", f"/api/tax-invoices/{iid}")["irn"] is None
    out = env.ok("POST", "acct@x.com", f"/api/einvoice/{iid}/generate")            # asks the IRP first, adopts what it holds
    assert out["irn"] in fake.store and fake.calls == 1 and out["mode"] == "IRP"
    assert [a["status"] for a in env.ok("GET", "acct@x.com", f"/api/einvoice/{iid}/attempts")] == ["OK", "UNCERTAIN"]


def test_einvoice_irp_rejection_is_reported(env, monkeypatch):
    einvoice_ready(env, monkeypatch=monkeypatch)
    class Rejecting:
        mode = "LIVE"
        def generate(self, payload, fy): raise irp.IrpError("2172", "Invalid HSN code")
        def lookup(self, *a): return None
    import app.modules.einvoice.routes as er
    monkeypatch.setattr(er, "get_provider", lambda: Rejecting())
    iid = approved_invoice(env, "EI-F")
    r = env.post("acct@x.com", f"/api/einvoice/{iid}/generate")
    assert r.status_code == 422 and "2172" in r.text and "Invalid HSN" in r.text
    assert env.ok("GET", "acct@x.com", f"/api/einvoice/{iid}/attempts")[0]["status"] == "FAILED"


def test_einvoice_number_is_short_only_for_einvoice_companies(env, monkeypatch):
    plain = issue_invoice(env, key="PLAIN-1")
    assert plain["invoice_number"].count("-") == 3                                   # AMA-INV-2627-0001 form is unchanged
