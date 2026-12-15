import re
import uuid
from pathlib import Path
from datetime import datetime
from decimal import Decimal
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Query
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session, joinedload
from app.core.deps import Scope, get_scope
from app.database import get_db
from app.modules.client_management.models import (
    Client, ClientBillingProfile, ClientTaxProfile, ClientCreditTerms,
    ClientKYCDocument, ClientTallyMapping
)
from app.modules.client_management.schemas import ClientCreate, ClientUpdate, ClientTallyMappingUpdate

router = APIRouter(prefix="/api/clients", tags=["Client Management"])
UPLOAD_ROOT = Path(__file__).resolve().parents[3] / "uploads" / "clients"
MAX_FILE_SIZE = 10 * 1024 * 1024
ALLOWED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".doc", ".docx", ".xls", ".xlsx"}

def _client_query(db, tenant_id, company_id):
    return db.query(Client).options(
        joinedload(Client.billing_profile),
        joinedload(Client.tax_profile),
        joinedload(Client.credit_terms),
        joinedload(Client.documents),
        joinedload(Client.tally_mapping),
    ).filter(Client.tenant_id == tenant_id, Client.company_id == company_id)

def _find_client(db, client_id, tenant_id, company_id):
    client = _client_query(db, tenant_id, company_id).filter(Client.id == client_id).first()
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")
    return client

def _validate_registration(gstin, pan, country):
    if country and country.strip().lower() == "india":
        if gstin and not re.fullmatch(r"[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]", gstin.strip().upper()):
            raise HTTPException(status_code=400, detail="GSTIN format appears invalid")
        if pan and not re.fullmatch(r"[A-Z]{5}[0-9]{4}[A-Z]", pan.strip().upper()):
            raise HTTPException(status_code=400, detail="PAN format appears invalid")

@router.get("/{client_id}")
def get_client(client_id: int, tenant_id: int, company_id: int, db: Session = Depends(get_db)):
    return _find_client(db, client_id, tenant_id, company_id)

@router.post("/")
def create_client(data: ClientCreate, tenant_id: int, company_id: int, db: Session = Depends(get_db)):
    code = data.client_code.strip()
    legal_name = data.legal_name.strip()
    if not code or not legal_name:
        raise HTTPException(status_code=400, detail="Client code and legal name are required")
    _validate_registration(data.gstin, data.pan, data.country)
    duplicate = db.query(Client).filter(
        Client.tenant_id == tenant_id, Client.company_id == company_id,
        (Client.client_code == code) | (Client.legal_name.ilike(legal_name))
    ).first()
    if duplicate:
        raise HTTPException(status_code=409, detail="A client with this code or legal name already exists")
    client = Client(tenant_id=tenant_id, company_id=company_id, client_code=code,
        legal_name=legal_name, trade_name=data.trade_name, country=data.country,
        overseas_registration=data.overseas_registration, notes=data.notes)
    client.billing_profile = ClientBillingProfile(**{k:getattr(data,k) for k in [
        "billing_contact_name","billing_email","billing_phone","accounts_contact_name","accounts_email","accounts_phone",
        "registered_address","billing_address","service_address","city","state","postal_code","address_country",
        "currency","invoice_frequency","billing_cycle","contract_reference","purchase_order_required"]})
    client.tax_profile = ClientTaxProfile(**{k:getattr(data,k) for k in [
        "gstin","pan","tax_treatment","place_of_supply","withholding_tax","remittance_route","export_classification"]})
    client.credit_terms = ClientCreditTerms(payment_terms_days=data.payment_terms_days,
        credit_limit=Decimal(str(data.credit_limit)) if data.credit_limit is not None else None)
    client.tally_mapping = ClientTallyMapping()
    db.add(client)
    db.commit()
    db.refresh(client)
    return {"message":"Client created successfully","id":client.id,"client_code":client.client_code}

@router.get("/")
def get_clients(tenant_id: int, company_id: int, search: str = "", status: str = "", db: Session = Depends(get_db)):
    query = _client_query(db, tenant_id, company_id)
    if search.strip():
        term = f"%{search.strip()}%"
        query = query.filter((Client.legal_name.ilike(term)) | (Client.trade_name.ilike(term)) | (Client.client_code.ilike(term)))
    if status:
        query = query.filter(Client.status == status.upper())
    return query.order_by(Client.created_at.desc()).all()

@router.patch("/{client_id}")
def update_client(client_id: int, data: ClientUpdate, tenant_id: int, company_id: int, db: Session = Depends(get_db)):
    client = _find_client(db, client_id, tenant_id, company_id)
    values = data.model_dump(exclude_unset=True)
    _validate_registration(values.get("gstin", client.tax_profile.gstin if client.tax_profile else None),
        values.get("pan", client.tax_profile.pan if client.tax_profile else None),
        values.get("country", client.country))
    master_fields = {"legal_name","trade_name","country","overseas_registration","notes","status"}
    billing_fields = set(ClientBillingProfile.__table__.columns.keys()) - {"id","client_id"}
    tax_fields = set(ClientTaxProfile.__table__.columns.keys()) - {"id","client_id","registration_verification_status"}
    credit_fields = {"payment_terms_days","credit_limit"}
    for key,value in values.items():
        if key in master_fields:
            setattr(client,key,value)
        elif key in billing_fields:
            setattr(client.billing_profile,key,value)
        elif key in tax_fields:
            setattr(client.tax_profile,key,value)
        elif key in credit_fields:
            setattr(client.credit_terms,key,Decimal(str(value)) if key=="credit_limit" and value is not None else value)
    db.commit()
    return {"message":"Client updated successfully","id":client.id}

@router.post("/{client_id}/stage")
def update_onboarding_stage(client_id: int, stage: str, tenant_id: int, company_id: int, db: Session = Depends(get_db)):
    client = _find_client(db, client_id, tenant_id, company_id)
    allowed = {"ONBOARDING","KYC","COMMERCIAL_VALIDATION","CREDIT_TERMS","FINANCE_APPROVAL","TALLY_MAPPING","ACTIVE"}
    stage = stage.upper()
    if stage not in allowed:
        raise HTTPException(status_code=400, detail="Invalid onboarding stage")
    if stage == "ACTIVE":
        if not client.finance_approved_at:
            raise HTTPException(status_code=400, detail="Finance approval is required before activation")
        if not client.billing_profile or not client.billing_profile.billing_email:
            raise HTTPException(status_code=400, detail="Billing email is required before activation")
        if not client.credit_terms or client.credit_terms.approval_status != "APPROVED":
            raise HTTPException(status_code=400, detail="Credit terms must be approved before activation")
        if not client.tally_mapping or client.tally_mapping.mapping_status != "MAPPED":
            raise HTTPException(status_code=400, detail="Tally mapping must be completed before activation")
    if stage == "COMMERCIAL_VALIDATION" and (not client.documents or not any(doc.verification_status == "VERIFIED" for doc in client.documents)):
        raise HTTPException(status_code=400, detail="Verify at least one client document before completing KYC")
    if stage == "CREDIT_TERMS":
        if client.onboarding_stage != "COMMERCIAL_VALIDATION":
            raise HTTPException(status_code=400, detail="Complete commercial validation first")
        if not client.billing_profile or not client.billing_profile.billing_email:
            raise HTTPException(status_code=400, detail="Billing email is required before credit terms")
    client.onboarding_stage = stage
    if stage == "ACTIVE":
        client.status = "ACTIVE"
    elif stage == "FINANCE_APPROVAL":
        client.status = "PENDING_APPROVAL"
    else:
        client.status = "DRAFT"
    db.commit()
    return {"message":"Onboarding stage updated","stage":stage,"status":client.status}

@router.post("/{client_id}/approve-finance")
def approve_client_finance(client_id: int, tenant_id: int, company_id: int, approved_by: str = "", scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    scope.require("FINANCE_REVIEWER", "APPROVER")
    approved_by = scope.actor
    client = _find_client(db, client_id, tenant_id, company_id)
    if not client.billing_profile or not client.billing_profile.billing_email:
        raise HTTPException(status_code=400, detail="Billing email is required")
    if not client.documents or not any(doc.verification_status == "VERIFIED" for doc in client.documents):
        raise HTTPException(status_code=400, detail="At least one KYC document must be verified")
    if not client.credit_terms or client.credit_terms.approval_status != "APPROVED":
        raise HTTPException(status_code=400, detail="Credit terms must be approved first")
    client.finance_approved_by = approved_by
    client.finance_approved_at = datetime.utcnow()
    client.onboarding_stage = "TALLY_MAPPING"
    client.status = "PENDING_APPROVAL"
    db.commit()
    return {"message": "Finance approval recorded; complete Tally mapping before activation"}


@router.post("/{client_id}/approve-credit")
def approve_credit_terms(client_id: int, tenant_id: int, company_id: int, approved_by: str = "", scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    scope.require("FINANCE_REVIEWER", "APPROVER")
    approved_by = scope.actor
    client = _find_client(db, client_id, tenant_id, company_id)
    client.credit_terms.approval_status = "APPROVED"
    client.credit_terms.approved_by = approved_by
    client.credit_terms.approved_at = datetime.utcnow()
    client.onboarding_stage = "FINANCE_APPROVAL"
    db.commit()
    return {"message":"Credit terms approved; finance approval is next"}

@router.put("/{client_id}/tally-mapping")
def update_tally_mapping(client_id: int, data: ClientTallyMappingUpdate, tenant_id: int, company_id: int, mapped_by: str = "", scope: Scope = Depends(get_scope), db: Session = Depends(get_db)):
    scope.require("ACCOUNTS", "FINANCE_REVIEWER")
    mapped_by = scope.actor
    client = _find_client(db, client_id, tenant_id, company_id)
    if not client.tally_mapping:
        client.tally_mapping = ClientTallyMapping()
    for key,value in data.model_dump(exclude_unset=True).items():
        setattr(client.tally_mapping,key,value)
    if client.tally_mapping.tally_party_ledger:
        client.tally_mapping.mapping_status = "MAPPED"
        client.tally_mapping.mapped_by = mapped_by
        client.tally_mapping.mapped_at = datetime.utcnow()
        if client.finance_approved_at and client.credit_terms and client.credit_terms.approval_status == "APPROVED" and client.billing_profile and client.billing_profile.billing_email:
            client.onboarding_stage = "ACTIVE"
            client.status = "ACTIVE"
    db.commit()
    return {"message":"Tally mapping saved","mapping_status":client.tally_mapping.mapping_status,"onboarding_stage":client.onboarding_stage}

@router.post("/{client_id}/documents")
async def upload_client_document(client_id: int, tenant_id: int, company_id: int,
    document_type: str = Query(...), file: UploadFile = File(...), db: Session = Depends(get_db)):
    client = _find_client(db, client_id, tenant_id, company_id)
    extension = Path(file.filename or "").suffix.lower()
    if extension not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Unsupported document type")
    content = await file.read(MAX_FILE_SIZE + 1)
    if len(content) > MAX_FILE_SIZE:
        raise HTTPException(status_code=413, detail="Maximum file size is 10 MB")
    if not content:
        raise HTTPException(status_code=400, detail="Empty file")
    folder = UPLOAD_ROOT / str(tenant_id) / str(company_id) / str(client_id)
    folder.mkdir(parents=True, exist_ok=True)
    storage_name = f"{uuid.uuid4().hex}{extension}"
    path = folder / storage_name
    path.write_bytes(content)
    storage_key = str(path.relative_to(UPLOAD_ROOT))
    document = ClientKYCDocument(client_id=client_id, document_type=document_type,
        original_filename=Path(file.filename).name, storage_key=storage_key,
        content_type=file.content_type, file_size=len(content))
    db.add(document)
    db.commit()
    db.refresh(document)
    return {"message":"Document uploaded","id":document.id}

@router.get("/{client_id}/documents")
def list_client_documents(client_id: int, tenant_id: int, company_id: int, db: Session = Depends(get_db)):
    client = _find_client(db, client_id, tenant_id, company_id)
    return client.documents

@router.get("/{client_id}/documents/{document_id}/file")
def download_client_document(client_id: int, document_id: int, tenant_id: int, company_id: int, db: Session = Depends(get_db)):
    client = _find_client(db, client_id, tenant_id, company_id)
    document = db.query(ClientKYCDocument).filter(
        ClientKYCDocument.id == document_id, ClientKYCDocument.client_id == client.id
    ).first()
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")
    root = UPLOAD_ROOT.resolve()
    path = (root / document.storage_key).resolve()
    if root not in path.parents or not path.is_file():
        raise HTTPException(status_code=404, detail="Document file not found")
    return FileResponse(path, media_type=document.content_type or "application/octet-stream",
        filename=document.original_filename)


@router.patch("/{client_id}/documents/{document_id}")
def update_document_status(client_id: int, document_id: int, verification_status: str,
    tenant_id: int, company_id: int, db: Session = Depends(get_db)):
    client = _find_client(db, client_id, tenant_id, company_id)
    document = db.query(ClientKYCDocument).filter(
        ClientKYCDocument.id==document_id, ClientKYCDocument.client_id==client.id
    ).first()
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")
    status = verification_status.upper()
    if status not in {"PENDING","VERIFIED","REJECTED"}:
        raise HTTPException(status_code=400, detail="Invalid verification status")
    document.verification_status = status
    db.commit()
    return {"message":"Document status updated"}
