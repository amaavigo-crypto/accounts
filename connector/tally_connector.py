"""Amaavigo Accounts -> TallyPrime connector (runs on the Windows machine with Tally).

Outbound only: polls the Accounts API over HTTPS, talks to Tally on
localhost:9000. Do NOT expose port 9000 to the internet.

Standard library only (Python 3.10+). Configure with environment variables
or a connector.ini next to this file:

  [connector]
  server_url = https://accounts.example.com
  token = <token from POST /api/integrations/tally/connectors>
  tally_url = http://127.0.0.1:9000
  poll_seconds = 15

Run:  python tally_connector.py           (loop)
      python tally_connector.py --once    (single pass, for testing)
      python tally_connector.py --ping    (check Tally is reachable)

STATUS: protocol-complete but NOT yet tested against a live TallyPrime.
Validate in the Tally POC (doc FIN-017) before production use.
"""
import configparser
import json
import logging
import os
import socket
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from decimal import Decimal
from xml.sax.saxutils import escape

log = logging.getLogger("tally_connector")


def load_config():
    cfg = configparser.ConfigParser()
    cfg.read(os.path.join(os.path.dirname(os.path.abspath(__file__)), "connector.ini"))
    sec = cfg["connector"] if cfg.has_section("connector") else {}
    get = lambda k, d=None: os.getenv("TALLY_CONNECTOR_" + k.upper(), sec.get(k, d) if sec else d)  # noqa: E731
    conf = {
        "server_url": (get("server_url") or "").rstrip("/"),
        "token": get("token"),
        "tally_url": get("tally_url", "http://127.0.0.1:9000"),
        "poll_seconds": int(get("poll_seconds", "15")),
        "tally_timeout": int(get("tally_timeout", "60")),
    }
    if not conf["server_url"] or not conf["token"]:
        sys.exit("server_url and token are required (connector.ini or TALLY_CONNECTOR_* env vars)")
    return conf


# ---------------- HTTP helpers ----------------

class TallyOffline(Exception):
    """Nothing reached Tally (connection refused / DNS)."""


class TallyUnknown(Exception):
    """Request may have reached Tally but no reliable response."""


def api(conf, path, body):
    req = urllib.request.Request(conf["server_url"] + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "X-Connector-Token": conf["token"]})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())


def tally(conf, xml: str) -> str:
    req = urllib.request.Request(conf["tally_url"], data=xml.encode("utf-8"), method="POST",
                                 headers={"Content-Type": "text/xml; charset=utf-8"})
    try:
        with urllib.request.urlopen(req, timeout=conf["tally_timeout"]) as r:
            return r.read().decode("utf-8", errors="replace")
    except urllib.error.URLError as e:
        reason = getattr(e, "reason", e)
        if isinstance(reason, (ConnectionRefusedError, socket.gaierror)):
            raise TallyOffline(str(reason))
        raise TallyUnknown(str(reason))
    except (socket.timeout, TimeoutError, ConnectionResetError) as e:
        raise TallyUnknown(str(e))


def _clean(text: str) -> str:
    # Tally sometimes emits control characters that break XML parsers.
    return "".join(ch for ch in text if ch in "\t\n\r" or ord(ch) >= 32)


# ---------------- Tally operations ----------------

def find_voucher(conf, company: str, reference: str) -> dict | None:
    """Reads a voucher back by our external reference (stored in REFERENCE)."""
    ref = reference.replace('"', "")
    xml = (
        "<ENVELOPE><HEADER><VERSION>1</VERSION><TALLYREQUEST>Export</TALLYREQUEST><TYPE>Collection</TYPE>"
        "<ID>AmaVchByRef</ID></HEADER><BODY><DESC><STATICVARIABLES>"
        f"<SVCURRENTCOMPANY>{escape(company)}</SVCURRENTCOMPANY><SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>"
        "</STATICVARIABLES><TDL><TDLMESSAGE>"
        '<COLLECTION NAME="AmaVchByRef" ISMODIFY="No"><TYPE>Voucher</TYPE>'
        "<FETCH>Date, VoucherNumber, Reference, MasterId, Guid, AllLedgerEntries.LedgerName, AllLedgerEntries.Amount, "
        "LedgerEntries.LedgerName, LedgerEntries.Amount</FETCH><FILTER>AmaRefFilter</FILTER></COLLECTION>"
        f'<SYSTEM TYPE="Formulae" NAME="AmaRefFilter">$Reference = "{escape(ref)}"</SYSTEM>'
        "</TDLMESSAGE></TDL></DESC></BODY></ENVELOPE>"
    )
    root = ET.fromstring(_clean(tally(conf, xml)))
    vouchers = root.findall(".//VOUCHER")
    if not vouchers:
        return None
    if len(vouchers) > 1:
        raise RuntimeError(f"{len(vouchers)} vouchers in Tally carry reference {reference}; duplicate suspected")
    v = vouchers[0]
    entries, total_debit = [], Decimal("0")
    for le in v.findall("ALLLEDGERENTRIES.LIST") + v.findall("LEDGERENTRIES.LIST"):
        name = (le.findtext("LEDGERNAME") or "").strip()
        amt_text = (le.findtext("AMOUNT") or "0").strip()
        if not name or not amt_text:
            continue
        amt = Decimal(amt_text)
        typ = "DEBIT" if amt < 0 else "CREDIT"
        entries.append({"ledger": name, "type": typ, "amount": f"{abs(amt):.2f}"})
        if amt < 0:
            total_debit += -amt
    raw_date = (v.findtext("DATE") or "").strip()
    return {
        "voucher_number": (v.findtext("VOUCHERNUMBER") or "").strip(),
        "master_id": (v.findtext("MASTERID") or "").strip(),
        "guid": (v.findtext("GUID") or "").strip(),
        "readback": {
            "date": f"{raw_date[:4]}-{raw_date[4:6]}-{raw_date[6:8]}" if len(raw_date) == 8 else None,
            "total_debit": f"{total_debit:.2f}",
            "ledger_entries": entries,
        },
    }


def parse_import(response: str) -> tuple[bool, str]:
    root = ET.fromstring(_clean(response))
    created = int(root.findtext(".//CREATED") or 0)
    errors = int(root.findtext(".//ERRORS") or 0)
    line_errors = [e.text for e in root.iter("LINEERROR") if e.text]
    if created >= 1 and errors == 0:
        return True, ""
    return False, "; ".join(line_errors) or f"created={created} errors={errors}"


def process(conf, job):
    company, ref = job["tally_company_name"], job["external_reference"]
    report = {"job_id": job["job_id"]}
    try:
        if job["mode"] == "RECONCILE_THEN_POST":
            found = find_voucher(conf, company, ref)
            if found:
                return {**report, "outcome": "ALREADY_EXISTS", "tally_voucher_number": found["voucher_number"],
                        "tally_master_id": found["master_id"], "tally_guid": found["guid"], "readback": found["readback"]}
        response = tally(conf, job["request_xml"])
        ok, error = parse_import(response)
        if not ok:
            return {**report, "outcome": "REJECTED", "error": error, "raw_response": response[:5000]}
        found = find_voucher(conf, company, ref)
        if not found:
            return {**report, "outcome": "UNKNOWN", "error": "Tally reported created but read-back found nothing", "raw_response": response[:5000]}
        return {**report, "outcome": "CREATED", "tally_voucher_number": found["voucher_number"], "tally_master_id": found["master_id"],
                "tally_guid": found["guid"], "readback": found["readback"], "raw_response": response[:5000]}
    except TallyOffline as e:
        return {**report, "outcome": "OFFLINE", "error": str(e)}
    except (TallyUnknown, ET.ParseError, RuntimeError) as e:
        return {**report, "outcome": "UNKNOWN", "error": str(e)}


def tally_version(conf) -> str | None:
    try:
        resp = tally(conf, "<ENVELOPE><HEADER><VERSION>1</VERSION><TALLYREQUEST>Export</TALLYREQUEST><TYPE>Function</TYPE>"
                           "<ID>$$SysInfo:Version</ID></HEADER><BODY><DESC></DESC></BODY></ENVELOPE>")
        return ET.fromstring(_clean(resp)).findtext(".//RESULT") or None
    except Exception:
        return None


def run_once(conf) -> int:
    claim = api(conf, "/api/integrations/tally/connector/claim", {"max_jobs": 10, "tally_version": tally_version(conf)})
    for job in claim["jobs"]:
        result = process(conf, job)
        log.info("job %s %s -> %s %s", job["job_id"], job["external_reference"], result["outcome"], result.get("error") or "")
        for attempt in range(5):
            try:
                api(conf, "/api/integrations/tally/connector/report", result)
                break
            except Exception as e:  # server unreachable: keep trying; the server marks the job UNCERTAIN on timeout
                log.warning("report failed (%s), retrying", e)
                time.sleep(2 ** attempt)
    return len(claim["jobs"])


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    conf = load_config()
    if "--ping" in sys.argv:
        print("Tally version:", tally_version(conf) or "NOT REACHABLE")
        return
    if "--once" in sys.argv:
        print("processed", run_once(conf))
        return
    while True:
        try:
            n = run_once(conf)
        except Exception as e:
            log.error("poll failed: %s", e)
            n = 0
        time.sleep(1 if n else conf["poll_seconds"])


if __name__ == "__main__":
    main()
