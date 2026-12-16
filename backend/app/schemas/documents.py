from datetime import datetime
from typing import Any, Optional
from pydantic import BaseModel
from app.models.documents import DocumentStatus, ProcessingStage


class DocumentJobOut(BaseModel):
    id: str
    document_id: str
    status: DocumentStatus
    detailed_stage: ProcessingStage
    retry_count: int
    max_retries: int
    failure_stage: Optional[str] = None
    error_message: Optional[str] = None
    attempt_history_json: Optional[list[dict[str, Any]]] = None
    created_at: datetime
    started_at: Optional[datetime] = None
    finished_at: Optional[datetime] = None

    model_config = {"from_attributes": True}


class DocumentOut(BaseModel):
    id: str
    firm_id: str
    client_workspace_id: str
    original_filename: str
    mime_type: str
    file_size_bytes: int
    sha256: str
    page_count: Optional[int] = None
    status: DocumentStatus
    detailed_stage: ProcessingStage
    document_type: Optional[str] = None
    failure_stage: Optional[str] = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    index_version: int
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class UploadItemResult(BaseModel):
    document: DocumentOut
    job: Optional[DocumentJobOut] = None
    deduplicated: bool = False
    message: str


class BatchUploadResponse(BaseModel):
    firm_id: str
    client_workspace_id: str
    uploaded_count: int
    deduplicated_count: int
    results: list[UploadItemResult]


class DocumentPageOut(BaseModel):
    id: str
    page_number: int
    extraction_method: str
    ocr_invoked: bool
    ocr_engine: Optional[str] = None
    ocr_confidence: Optional[float] = None
    page_width: Optional[float] = None
    page_height: Optional[float] = None
    rotation_applied: int
    raw_text: str
    normalized_text: str
    blocks_json: Optional[list[dict[str, Any]]] = None
    tables_json: Optional[list[dict[str, Any]]] = None

    model_config = {"from_attributes": True}


class ExtractionWarningOut(BaseModel):
    id: str
    page_number: Optional[int] = None
    warning_type: str
    severity: str
    message: str
    source_text: Optional[str] = None
    bbox_json: Optional[dict[str, Any]] = None

    model_config = {"from_attributes": True}


class InvoiceLineItemOut(BaseModel):
    id: str
    page_number: int
    row_index: int
    sku: Optional[str] = None
    description: str
    hsn: Optional[str] = None
    quantity: Optional[float] = None
    unit: Optional[str] = None
    unit_price: Optional[float] = None
    tax_rate: Optional[str] = None
    amount: Optional[float] = None
    source_text: Optional[str] = None
    bbox_json: Optional[dict[str, Any]] = None

    model_config = {"from_attributes": True}


class InvoiceOut(BaseModel):
    id: str
    document_subtype: str
    vendor_name: Optional[str] = None
    vendor_gstin: Optional[str] = None
    manufacturer_name: Optional[str] = None
    manufacturer_gstin: Optional[str] = None
    bill_to_name: Optional[str] = None
    bill_to_gstin: Optional[str] = None
    invoice_number: Optional[str] = None
    reference_number: Optional[str] = None
    invoice_date: Optional[str] = None
    currency: Optional[str] = None
    subtotal_amount: Optional[float] = None
    tax_amount: Optional[float] = None
    displayed_total: Optional[float] = None
    calculated_line_total: Optional[float] = None
    total_mismatch_flag: bool
    provenance_json: Optional[dict[str, Any]] = None
    line_items: list[InvoiceLineItemOut] = []

    model_config = {"from_attributes": True}


class DocumentExtractionResponse(BaseModel):
    document: DocumentOut
    pages: list[DocumentPageOut]
    warnings: list[ExtractionWarningOut]
    invoices: list[InvoiceOut]
    structured_data: Optional[dict[str, Any]] = None


class RetryDocumentRequest(BaseModel):
    simulate_transient_failures: int = 0
    simulate_stage: Optional[str] = None
