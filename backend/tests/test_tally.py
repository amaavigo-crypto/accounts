from conftest import D, issue_invoice


def connector(env):
    c = env.ok("POST", "admin@x.com", "/api/integrations/tally/connectors", status=201, json={"name": "Office PC"})
    return {"X-Connector-Token": c["token"]}


def readback_for(job):
    p = job["payload"]
    return {"date": p["voucher_date"], "total_debit": p["total_amount"],
            "ledger_entries": [{"ledger": l["ledger"], "type": l["type"], "amount": l["amount"]} for l in p["ledger_entries"]]}


def test_outbox_claim_verify(env):
    inv = issue_invoice(env)
    h = connector(env)
    jobs = env.c.post("/api/integrations/tally/connector/claim", json={"max_jobs": 5}, headers=h).json()["jobs"]
    assert len(jobs) == 1 and jobs[0]["mode"] == "POST"
    xml = jobs[0]["request_xml"]
    assert "<SVCURRENTCOMPANY>Amaavigo Digital Solutions LLP</SVCURRENTCOMPANY>" in xml
    assert "<AMOUNT>-118000.00</AMOUNT>" in xml and "<BILLTYPE>New Ref</BILLTYPE>" in xml
    # second claim returns nothing (already SENT)
    assert env.c.post("/api/integrations/tally/connector/claim", json={}, headers=h).json()["jobs"] == []
    r = env.c.post("/api/integrations/tally/connector/report", headers=h, json={
        "job_id": jobs[0]["job_id"], "outcome": "CREATED", "tally_voucher_number": "1", "tally_master_id": "99",
        "readback": readback_for(jobs[0])})
    assert r.json()["status"] == "VERIFIED"
    j = env.ok("GET", "acct@x.com", f"/api/ledger/journals/{inv['journal_id']}")
    assert j["sync_status"] == "VERIFIED"


def test_readback_mismatch_raises_critical(env):
    issue_invoice(env)
    h = connector(env)
    job = env.c.post("/api/integrations/tally/connector/claim", json={}, headers=h).json()["jobs"][0]
    rb = readback_for(job)
    rb["total_debit"] = "117000.00"
    r = env.c.post("/api/integrations/tally/connector/report", headers=h, json={"job_id": job["job_id"], "outcome": "CREATED", "readback": rb})
    assert r.json()["status"] == "REVIEW"
    exc = env.ok("GET", "appr@x.com", "/api/governance/exceptions")
    assert any(e["code"] == "TALLY_READBACK_MISMATCH" and e["severity"] == "CRITICAL" for e in exc)


def test_uncertain_requires_reconcile_and_offline_requeues(env):
    issue_invoice(env)
    h = connector(env)
    job = env.c.post("/api/integrations/tally/connector/claim", json={}, headers=h).json()["jobs"][0]
    env.c.post("/api/integrations/tally/connector/report", headers=h, json={"job_id": job["job_id"], "outcome": "UNKNOWN", "error": "timeout"})
    job2 = env.c.post("/api/integrations/tally/connector/claim", json={}, headers=h).json()["jobs"][0]
    assert job2["job_id"] == job["job_id"] and job2["mode"] == "RECONCILE_THEN_POST"
    r = env.c.post("/api/integrations/tally/connector/report", headers=h, json={
        "job_id": job2["job_id"], "outcome": "ALREADY_EXISTS", "readback": readback_for(job2)})
    assert r.json()["status"] == "VERIFIED"


def test_rejected_then_retry(env):
    issue_invoice(env)
    h = connector(env)
    job = env.c.post("/api/integrations/tally/connector/claim", json={}, headers=h).json()["jobs"][0]
    r = env.c.post("/api/integrations/tally/connector/report", headers=h, json={"job_id": job["job_id"], "outcome": "REJECTED", "error": "Ledger 'X' does not exist"})
    assert r.json()["status"] == "FAILED"
    env.ok("POST", "acct@x.com", f"/api/integrations/tally/outbox/{job['job_id']}/retry")
    assert len(env.c.post("/api/integrations/tally/connector/claim", json={}, headers=h).json()["jobs"]) == 1


def test_bad_token_and_missing_mapping(env):
    assert env.c.post("/api/integrations/tally/connector/claim", json={}, headers={"X-Connector-Token": "nope"}).status_code == 401
    acc = env.accounts["4000"]
    env.ok("PATCH", "admin@x.com", f"/api/foundation/accounts/{acc['id']}", json={"tally_ledger_name": None})
    inv = issue_invoice(env)
    j = env.ok("GET", "acct@x.com", f"/api/ledger/journals/{inv['journal_id']}")
    assert j["sync_status"] == "REVIEW"
    assert any(e["code"] == "TALLY_MAPPING_MISSING" for e in env.ok("GET", "appr@x.com", "/api/governance/exceptions"))
