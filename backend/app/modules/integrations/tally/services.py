from datetime import datetime, timedelta
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.audit import audit, raise_exception
from app.core.config import settings
from app.core.deps import Scope
from app.modules.integrations.tally.models import TallyOutbox
from app.modules.integrations.tally.xml import canonical_payload, voucher_xml
from app.shared.models import Company


def enqueue_journal(db: Session, scope: Scope, entry) -> TallyOutbox | None:
    """Writes the outbox row in the same transaction as the approved journal.
    Missing ledger mappings block sync and raise a mapping exception, but the
    journal itself stays booked."""
    existing = db.query(TallyOutbox).filter(TallyOutbox.journal_id == entry.id).first()
    if existing:
        return existing
    company = db.get(Company, scope.company_id)
    db.flush()
    db.refresh(entry)
    missing = sorted({l.account.code + " " + l.account.name for l in entry.lines
                      if not l.party_ledger_name and not l.account.tally_ledger_name})
    if not company.tally_company_name or missing:
        entry.sync_status = "REVIEW"
        msg = ("Tally company name not configured" if not company.tally_company_name
               else "Unknown Tally ledger for: " + ", ".join(missing))
        raise_exception(db, scope.tenant_id, scope.company_id, "TALLY_MAPPING_MISSING", msg,
                        severity="HIGH", owner_role="FINANCE_REVIEWER", entity_type="journal", entity_id=entry.id)
        return None
    payload = canonical_payload(company, entry)
    item = TallyOutbox(
        tenant_id=scope.tenant_id, company_id=scope.company_id, journal_id=entry.id,
        external_reference=payload["external_reference"], tally_company_name=company.tally_company_name,
        voucher_type=entry.voucher_type, payload=payload,
        request_xml=voucher_xml(company.tally_company_name, payload), status="QUEUED",
    )
    db.add(item)
    entry.sync_status = "QUEUED"
    return item


def requeue_for_entry(db: Session, scope: Scope, entry):
    """After fixing ledger mappings, rebuild and queue a journal in REVIEW."""
    item = db.query(TallyOutbox).filter(TallyOutbox.journal_id == entry.id).first()
    if item:
        if item.status not in {"FAILED"}:
            raise HTTPException(status_code=409, detail=f"Outbox item is {item.status}; only FAILED items can be rebuilt")
        db.delete(item)
        db.flush()
    return enqueue_journal(db, scope, entry)


def sweep_stale_claims(db: Session):
    """Claimed jobs with no report become UNCERTAIN: the voucher may exist in Tally."""
    cutoff = datetime.utcnow() - timedelta(seconds=settings.TALLY_CLAIM_TIMEOUT_SECONDS)
    stale = db.query(TallyOutbox).filter(TallyOutbox.status == "SENT", TallyOutbox.claimed_at < cutoff).all()
    for item in stale:
        _set_status(db, item, "UNCERTAIN", "No report from connector before timeout")
    return len(stale)


def _set_status(db: Session, item: TallyOutbox, status: str, error: str | None = None):
    from app.modules.ledger.models import JournalEntry
    item.status = status
    if error:
        item.last_error = error
    entry = db.get(JournalEntry, item.journal_id)
    entry.sync_status = status


def readback_matches(item: TallyOutbox, readback: dict | None) -> tuple[bool, str]:
    """Compares what Tally stored with what we sent."""
    if not readback:
        return False, "No read-back data"
    want_total = Decimal(item.payload["total_amount"])
    got_total = Decimal(str(readback.get("total_debit", "0")))
    if want_total != got_total:
        return False, f"Total mismatch: sent {want_total}, Tally has {got_total}"
    if readback.get("date") and readback["date"].replace("-", "") != item.payload["voucher_date"].replace("-", ""):
        return False, "Date mismatch"
    sent = {(le["ledger"].strip().lower(), le["type"], Decimal(le["amount"])) for le in item.payload["ledger_entries"]}
    got_lines = readback.get("ledger_entries")
    if got_lines is not None:
        got = {(g["ledger"].strip().lower(), g["type"], Decimal(str(g["amount"]))) for g in got_lines}
        if got != sent:
            return False, "Ledger lines differ between sent voucher and Tally voucher"
    return True, "OK"


def apply_report(db: Session, item: TallyOutbox, outcome: str, data: dict):
    if item.status not in {"SENT", "UNCERTAIN"}:
        raise HTTPException(status_code=409, detail=f"Job is {item.status}")
    item.last_response = (data.get("raw_response") or "")[:20000]
    if outcome == "CREATED" or outcome == "ALREADY_EXISTS":
        ok, why = readback_matches(item, data.get("readback"))
        if ok:
            item.tally_voucher_number = data.get("tally_voucher_number")
            item.tally_master_id = data.get("tally_master_id")
            item.tally_guid = data.get("tally_guid")
            item.verified_at = datetime.utcnow()
            item.last_error = None
            _set_status(db, item, "VERIFIED")
        else:
            _set_status(db, item, "REVIEW", why)
            raise_exception(db, item.tenant_id, item.company_id, "TALLY_READBACK_MISMATCH",
                            f"Voucher {item.external_reference}: {why}", severity="CRITICAL",
                            owner_role="FINANCE_REVIEWER", entity_type="journal", entity_id=item.journal_id)
    elif outcome == "REJECTED":
        _set_status(db, item, "FAILED", data.get("error") or "Tally rejected the voucher")
        raise_exception(db, item.tenant_id, item.company_id, "TALLY_IMPORT_REJECTED",
                        f"Voucher {item.external_reference}: {item.last_error}", severity="HIGH",
                        owner_role="FINANCE_REVIEWER", entity_type="journal", entity_id=item.journal_id)
    elif outcome == "UNKNOWN":
        _set_status(db, item, "UNCERTAIN", data.get("error") or "Indeterminate result")
    elif outcome == "OFFLINE":
        # Nothing reached Tally: safe to queue again.
        item.status = "QUEUED"
        item.last_error = data.get("error") or "Tally offline"
        _set_status(db, item, "QUEUED")
    else:
        raise HTTPException(status_code=422, detail="Unknown outcome")


def retry(db: Session, scope: Scope, item: TallyOutbox):
    """Manual retry. FAILED -> rebuild payload; UNCERTAIN/REVIEW -> connector
    must reconcile (search Tally by reference) before posting again."""
    if item.status == "FAILED":
        from app.modules.ledger.models import JournalEntry
        entry = db.get(JournalEntry, item.journal_id)
        company = db.get(Company, scope.company_id)
        payload = canonical_payload(company, entry)
        item.payload = payload
        item.request_xml = voucher_xml(company.tally_company_name, payload)
        _set_status(db, item, "QUEUED")
    elif item.status in {"UNCERTAIN", "REVIEW"}:
        # Stays reconcile-first: the connector receives mode=RECONCILE_THEN_POST.
        _set_status(db, item, "UNCERTAIN")
    else:
        raise HTTPException(status_code=409, detail=f"Cannot retry a {item.status} job")
    audit(db, scope, "TALLY_RETRY", "tally_outbox", item.id)
