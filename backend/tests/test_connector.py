"""Runs the Windows connector against a fake TallyPrime HTTP server."""
import importlib.util
import pathlib
import re
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from conftest import issue_invoice

spec = importlib.util.spec_from_file_location("tc", pathlib.Path(__file__).parents[2] / "connector" / "tally_connector.py")
tc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tc)


class FakeTally(BaseHTTPRequestHandler):
    vouchers: dict = {}
    import_count = 0

    def log_message(self, *a):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        if "<TALLYREQUEST>Import Data</TALLYREQUEST>" in body:
            ref = re.search(r"<REFERENCE>(.*?)</REFERENCE>", body).group(1)
            FakeTally.import_count += 1
            FakeTally.vouchers[ref] = body
            out = "<RESPONSE><CREATED>1</CREATED><ERRORS>0</ERRORS><LASTVCHID>7</LASTVCHID></RESPONSE>"
        elif "AmaVchByRef" in body:
            ref = re.search(r'\$Reference = "(.*?)"', body).group(1)
            v = FakeTally.vouchers.get(ref)
            if not v:
                out = "<ENVELOPE><BODY><DATA><COLLECTION></COLLECTION></DATA></BODY></ENVELOPE>"
            else:
                date = re.search(r"<DATE>(\d+)</DATE>", v).group(1)
                entries = "".join(f"<ALLLEDGERENTRIES.LIST><LEDGERNAME>{n}</LEDGERNAME><AMOUNT>{a}</AMOUNT></ALLLEDGERENTRIES.LIST>"
                                  for n, a in re.findall(r"<LEDGERNAME>(.*?)</LEDGERNAME>.*?<AMOUNT>(.*?)</AMOUNT>", v))
                out = (f"<ENVELOPE><BODY><DATA><COLLECTION><VOUCHER><DATE>{date}</DATE><VOUCHERNUMBER>1</VOUCHERNUMBER>"
                       f"<MASTERID>55</MASTERID><GUID>g-1</GUID>{entries}</VOUCHER></COLLECTION></DATA></BODY></ENVELOPE>")
        else:
            out = "<RESPONSE><RESULT>TallyPrime 7.0</RESULT></RESPONSE>"
        data = out.encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def test_connector_end_to_end(env, monkeypatch):
    FakeTally.vouchers, FakeTally.import_count = {}, 0
    srv = HTTPServer(("127.0.0.1", 0), FakeTally)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    token = env.ok("POST", "admin@x.com", "/api/integrations/tally/connectors", status=201, json={"name": "PC"})["token"]
    conf = {"server_url": "", "token": token, "tally_url": f"http://127.0.0.1:{srv.server_port}", "poll_seconds": 1, "tally_timeout": 5}

    def fake_api(conf, path, body):
        r = env.c.post(path, json=body, headers={"X-Connector-Token": conf["token"]})
        assert r.status_code == 200, r.text
        return r.json()
    monkeypatch.setattr(tc, "api", fake_api)

    inv = issue_invoice(env)
    assert tc.run_once(conf) == 1
    j = env.ok("GET", "acct@x.com", f"/api/ledger/journals/{inv['journal_id']}")
    assert j["sync_status"] == "VERIFIED"

    # Simulate a lost response: job is UNCERTAIN, connector must reconcile, not re-import.
    item = env.ok("GET", "acct@x.com", "/api/integrations/tally/outbox")[0]
    from app.database import SessionLocal
    from app.modules.integrations.tally.models import TallyOutbox
    db = SessionLocal(); row = db.get(TallyOutbox, item["id"]); row.status = "UNCERTAIN"; db.commit(); db.close()
    before = FakeTally.import_count
    assert tc.run_once(conf) == 1
    assert FakeTally.import_count == before  # no duplicate voucher
    srv.shutdown()
