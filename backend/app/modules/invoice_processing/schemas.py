from datetime import datetime
from typing import Optional, Any

from pydantic import BaseModel


class InvoiceDocumentResponse(BaseModel):
    id: int
    original_filename: str
    content_type: str
    file_size: int
    processing_status: str
    uploaded_at: datetime

    extracted_at: Optional[datetime] = None
    extraction_error: Optional[str] = None

    ai_extracted_data: Optional[dict[str, Any]] = None
    ai_extraction_status: Optional[str] = None
    ai_extracted_at: Optional[datetime] = None
    ai_extraction_error: Optional[str] = None
    ai_extraction_model: Optional[str] = None

    matched_vendor_id: Optional[int] = None
    vendor_match_status: Optional[str] = None
    vendor_match_method: Optional[str] = None
    vendor_match_message: Optional[str] = None
    vendor_matched_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class InvoiceAIExtractionResponse(BaseModel):
    message: str
    invoice_id: int
    ai_extraction_status: str
    ai_extraction_model: Optional[str] = None
    ai_extracted_data: Optional[dict[str, Any]] = None


class VendorMatchResponse(BaseModel):
    invoice_id: int
    vendor_match_status: str
    vendor_match_method: Optional[str] = None
    vendor_match_message: Optional[str] = None
    vendor_matched_at: Optional[datetime] = None
    matched_vendor: Optional[dict[str, Any]] = None