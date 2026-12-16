from datetime import date

from tests.conftest import D


def _body(api, **line):
    return {"client_id": api.client_id, "issue_date": str(date.today()),
            "lines": [{"service_item_id": api.service_id, "quantity": "2", "unit_price": "10000", **line}]}


def test_service_fills_description_sac_and_gst_rate(env):
    api = env
    p = api.ok("POST", "acct@x.com", "/api/proforma-invoices/", json=_body(api, tax_rate="5"))
    ln = p["lines"][0]
    assert ln["description"] == "AI automation services"      # defaulted from the service name
    assert ln["sac"] == "998314" and ln["gst_rule_code"] == "GST18"
    assert D(ln["tax_rate"]) == D("18")                          # client-sent 5% ignored; approved rule wins
    assert D(p["subtotal"]) == D("20000") and D(p["estimated_tax_total"]) == D("3600") and D(p["total_amount"]) == D("23600")


def test_custom_description_kept_and_discount_applied(env):
    api = env
    p = api.ok("POST", "acct@x.com", "/api/proforma-invoices/", json=_body(api, description="Phase 1 build", discount_amount="1000"))
    assert p["lines"][0]["description"] == "Phase 1 build"
    assert D(p["estimated_tax_total"]) == D("3420") and D(p["total_amount"]) == D("22420")


def test_no_approved_rule_stops_calculation(env):
    api = env
    far = str(date(2090, 1, 1))
    # Rules are effective-dated; a date before any approved rule must stop, not guess a rate.
    body = _body(api); body["issue_date"] = str(date(2001, 1, 1))
    r = api.post("acct@x.com", "/api/proforma-invoices/", json=body)
    assert r.status_code == 422 and "tax rule" in r.text.lower()


def test_line_needs_service_or_description_and_unknown_service(env):
    api = env
    body = {"client_id": api.client_id, "issue_date": str(date.today()),
            "lines": [{"quantity": "1", "unit_price": "100"}]}
    assert api.post("acct@x.com", "/api/proforma-invoices/", json=body).status_code == 422
    assert api.post("acct@x.com", "/api/proforma-invoices/", json=_body(api, service_item_id=99999)).status_code == 422


def test_services_list_carries_rate_for_date_and_default_rate(env):
    api = env
    api.ok("PATCH", "admin@x.com", f"/api/foundation/services/{api.service_id}", json={"default_rate": "12500"})
    rows = api.ok("GET", "acct@x.com", "/api/foundation/services", params={"on": str(date.today())})
    s = next(x for x in rows if x["id"] == api.service_id)
    assert D(s["gst_rate"]) == D("18") and D(s["default_rate"]) == D("12500")
    old = api.ok("GET", "acct@x.com", "/api/foundation/services", params={"on": "2001-01-01"})
    assert next(x for x in old if x["id"] == api.service_id)["gst_rate"] is None


def test_proforma_workflow_and_pdf(env):
    api = env
    p = api.ok("POST", "acct@x.com", "/api/proforma-invoices/", json=_body(api))
    api.ok("PATCH", "acct@x.com", f"/api/proforma-invoices/{p['id']}/status", json={"status": "PENDING_APPROVAL"})
    # maker cannot approve own submission
    assert api.c.patch(f"/api/proforma-invoices/{p['id']}/status", json={"status": "APPROVED"},
                       params={"tenant_id": api.tenant_id, "company_id": api.company_id},
                       headers={"Authorization": f"Bearer {api.tokens['acct@x.com']}"}).status_code == 403
    api.ok("PATCH", "appr@x.com", f"/api/proforma-invoices/{p['id']}/status", json={"status": "APPROVED"})
    r = api.get("appr@x.com", f"/api/proforma-invoices/{p['id']}/pdf")
    assert r.status_code == 200 and r.content[:4] == b"%PDF"
