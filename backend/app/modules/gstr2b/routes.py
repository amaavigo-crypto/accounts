import hashlib
import json
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.audit import audit, raise_exception
from app.core.deps import Scope, get_scope, require_roles
from app.core.money import ZERO
from app.database import get_db
from app.modules.accounts_payable.models import VendorBill
from app.modules.gstr2b.models import Gstr2bImport, Gstr2bInvoice
from app.modules.gstr2b.services import books_not_in_2b, match_import, parse_2b, period_end

router = APIRouter(prefix="/api/gstr2b", tags=["GSTR-2B matching"])
ROLES = ("ACCOUNTS", "FINANCE_REVIEWER", "CA")
MAX_BYTES = 20 * 1024 * 1024


class ResolveIn(BaseModel):
    resolution: str = Field(pattern="^(ACCEPTED|IGNORED|DISPUTED)$")
    note: Optional[str] = None


class LinkIn(BaseModel):
    vendor_bill_id: int


def ser_import(i: Gstr2bImport) -> dict:
    return {f: getattr(i, f) for f in ["id", "period", "portal_gstin", "status", "summary", "uploaded_by", "uploaded_at"]}


def ser_row(r: Gstr2bInvoice) -> dict:
    return {f: getattr(r, f) for f in ["id", "supplier_gstin", "supplier_name", "doc_type", "doc_no", "doc_date", "taxable", "igst", "cgst",
                                        "sgst", "cess", "itc_available", "reverse_charge", "match_status", "vendor_bill_id", "note",
                                        "resolution", "resolution_note", "resolved_by"]}


@router.post("/upload", status_code=201)
async def upload(file: UploadFile = File(...), scope: Scope = Depends(require_roles(*ROLES)), db: Session = Depends(get_db)):
    raw = await file.read()
    if len(raw) > MAX_BYTES:
        raise HTTPException(status_code=413, detail="File too large (max 20 MB)")
    try:
        parsed = parse_2b(json.loads(raw.decode("utf-8-sig")))
    except (ValueError, UnicodeDecodeError) as e:
        raise HTTPException(status_code=422, detail=f"Could not read the file: {e}")
    digest = hashlib.sha256(raw).hexdigest()
    if db.query(Gstr2bImport).filter(Gstr2bImport.company_id == scope.company_id, Gstr2bImport.file_hash == digest).first():
        raise HTTPException(status_code=409, detail="This exact file was already uploaded")
    from app.modules.foundation.services import get_company
    co = get_company(db, scope)
    if co.gstin and parsed["portal_gstin"] and co.gstin.upper() != parsed["portal_gstin"]:
        raise HTTPException(status_code=422, detail=f"This GSTR-2B belongs to {parsed['portal_gstin']}, not this company ({co.gstin})")
    for old in db.query(Gstr2bImport).filter(Gstr2bImport.company_id == scope.company_id, Gstr2bImport.period == parsed["period"],
                                             Gstr2bImport.status == "ACTIVE"):
        old.status = "SUPERSEDED"
    imp = Gstr2bImport(tenant_id=scope.tenant_id, company_id=scope.company_id, period=parsed["period"], portal_gstin=parsed["portal_gstin"],
                       file_hash=digest, uploaded_by=scope.actor)
    db.add(imp)
    db.flush()
    for r in parsed["rows"]:
        db.add(Gstr2bInvoice(import_id=imp.id, company_id=scope.company_id, **r))
    db.flush()
    match_import(db, imp)
    audit(db, scope, "GSTR2B_IMPORTED", "gstr2b_import", imp.id, {"period": imp.period, "rows": len(parsed["rows"])})
    c = imp.summary["counts"]
    if c.get("MISSING_IN_BOOKS") or c.get("AMOUNT_MISMATCH"):
        raise_exception(db, scope.tenant_id, scope.company_id, f"GSTR2B_REVIEW_{imp.period}",
                        f"GSTR-2B {imp.period}: {c.get('MISSING_IN_BOOKS', 0)} invoice(s) missing in books, {c.get('AMOUNT_MISMATCH', 0)} amount mismatch(es). Review before claiming ITC.",
                        severity="MEDIUM", owner_role="ACCOUNTS", entity_type="gstr2b_import", entity_id=imp.id)
    db.commit()
    return ser_import(imp)


@router.get("/imports")
def imports(scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    return [ser_import(i) for i in db.query(Gstr2bImport).filter(Gstr2bImport.company_id == scope.company_id).order_by(Gstr2bImport.period.desc(), Gstr2bImport.id.desc())]


def _imp(db, scope, iid) -> Gstr2bImport:
    imp = db.query(Gstr2bImport).filter(Gstr2bImport.id == iid, Gstr2bImport.company_id == scope.company_id).first()
    if not imp:
        raise HTTPException(status_code=404, detail="Import not found")
    return imp


@router.get("/imports/{iid}")
def detail(iid: int, status: Optional[str] = None, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    imp = _imp(db, scope, iid)
    q = db.query(Gstr2bInvoice).filter(Gstr2bInvoice.import_id == iid)
    if status:
        q = q.filter(Gstr2bInvoice.match_status == status)
    return {**ser_import(imp), "rows": [ser_row(r) for r in q.order_by(Gstr2bInvoice.supplier_gstin, Gstr2bInvoice.doc_no)]}


@router.post("/imports/{iid}/rematch")
def rematch(iid: int, scope: Scope = Depends(require_roles(*ROLES)), db: Session = Depends(get_db)):
    imp = _imp(db, scope, iid)
    match_import(db, imp)
    audit(db, scope, "GSTR2B_REMATCHED", "gstr2b_import", imp.id)
    db.commit()
    return ser_import(imp)


@router.get("/imports/{iid}/books-not-in-2b")
def not_in_2b(iid: int, scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    imp = _imp(db, scope, iid)
    rows = books_not_in_2b(db, scope.company_id, period_end(imp.period))
    return {"period": imp.period, "rows": rows, "itc_at_risk": sum((r["tax"] or ZERO for r in rows), ZERO)}


@router.post("/rows/{rid}/resolve")
def resolve(rid: int, data: ResolveIn, scope: Scope = Depends(require_roles(*ROLES)), db: Session = Depends(get_db)):
    r = db.query(Gstr2bInvoice).filter(Gstr2bInvoice.id == rid, Gstr2bInvoice.company_id == scope.company_id).first()
    if not r:
        raise HTTPException(status_code=404, detail="Row not found")
    r.resolution, r.resolution_note, r.resolved_by = data.resolution, data.note, scope.actor
    audit(db, scope, "GSTR2B_ROW_RESOLVED", "gstr2b_invoice", r.id, {"resolution": data.resolution})
    db.commit()
    return ser_row(r)


@router.post("/rows/{rid}/link")
def link(rid: int, data: LinkIn, scope: Scope = Depends(require_roles(*ROLES)), db: Session = Depends(get_db)):
    """Manually ties a GSTR-2B line to a vendor bill when the numbers differ in a way the rules cannot see."""
    r = db.query(Gstr2bInvoice).filter(Gstr2bInvoice.id == rid, Gstr2bInvoice.company_id == scope.company_id).first()
    b = db.query(VendorBill).filter(VendorBill.id == data.vendor_bill_id, VendorBill.company_id == scope.company_id).first()
    if not r or not b:
        raise HTTPException(status_code=404, detail="Row or bill not found")
    r.vendor_bill_id, r.match_status, r.note = b.id, "MATCHED", "MANUAL"
    audit(db, scope, "GSTR2B_ROW_LINKED", "gstr2b_invoice", r.id, {"vendor_bill_id": b.id})
    db.commit()
    return ser_row(r)
