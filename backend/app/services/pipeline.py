import logging
import time
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy.orm import Session
from app.core.cache import firm_limiter
from app.core.config import get_settings
from app.core import database as db_mod
from app.models.auth import ClientWorkspace
from app.models.documents import (
    Document,
    DocumentChunk,
    DocumentJob,
    DocumentPage,
    DocumentStatus,
    ExtractionWarning,
    Invoice,
    InvoiceLineItem,
    ProcessingStage,
)
from app.services.chunking import build_document_chunks
from app.services.embeddings import EmbeddingStageError, embedding_service
from app.services.extraction import ExtractionStageError, extract_document_bytes
from app.services.storage import get_storage_backend

logger = logging.getLogger("practice_desk.pipeline")


class TransientStageError(Exception):
    def __init__(self, stage: str, message: str):
        super().__init__(message)
        self.stage = stage
        self.message = message


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _clear_extraction_artifacts(db: Session, document_id: str) -> None:
    """Idempotency guard: remove partial extraction/invoice artifacts before re-writing."""
    db.query(InvoiceLineItem).filter(InvoiceLineItem.document_id == document_id).delete(synchronize_session=False)
    db.query(Invoice).filter(Invoice.document_id == document_id).delete(synchronize_session=False)
    db.query(ExtractionWarning).filter(ExtractionWarning.document_id == document_id).delete(synchronize_session=False)
    db.query(DocumentPage).filter(DocumentPage.document_id == document_id).delete(synchronize_session=False)
    db.flush()


def _clear_indexing_artifacts(db: Session, document_id: str) -> None:
    """Idempotency guard: remove partial chunks/embeddings before re-writing."""
    db.query(DocumentChunk).filter(DocumentChunk.document_id == document_id).delete(synchronize_session=False)
    db.flush()


def process_document_job(
    job_id: str,
    db: Optional[Session] = None,
    sleep_backoff: bool = True,
) -> DocumentJob:
    """Execute extraction -> chunking -> embedding -> indexing with idempotency and finite retries."""
    owns_session = db is None
    session = db or db_mod.SessionLocal()
    settings = get_settings()

    try:
        job = session.get(DocumentJob, job_id)
        if not job:
            raise ValueError(f"DocumentJob not found: {job_id}")

        doc = session.get(Document, job.document_id)
        if not doc:
            raise ValueError(f"Document not found for job: {job.document_id}")

        # Noisy-neighbor fairness guard per firm
        acquired = firm_limiter.try_acquire(doc.firm_id, settings.PER_FIRM_CONCURRENT_JOBS)
        if not acquired:
            # Brief wait for fairness slot if saturated
            for _ in range(10):
                if sleep_backoff:
                    time.sleep(0.25)
                acquired = firm_limiter.try_acquire(doc.firm_id, settings.PER_FIRM_CONCURRENT_JOBS)
                if acquired:
                    break

        try:
            attempt_history = list(job.attempt_history_json or [])
            storage = get_storage_backend()
            raw_bytes = storage.get_bytes(doc.storage_key)

            while True:
                attempt_num = job.retry_count + 1
                if not job.started_at:
                    job.started_at = _utcnow()

                try:
                    # ---------------- STAGE 1: EXTRACTING ----------------
                    doc.status = DocumentStatus.PROCESSING
                    doc.detailed_stage = ProcessingStage.EXTRACTING
                    doc.failure_stage = None
                    doc.error_code = None
                    doc.error_message = None
                    job.status = DocumentStatus.PROCESSING
                    job.detailed_stage = ProcessingStage.EXTRACTING
                    job.failure_stage = None
                    job.error_message = None
                    session.commit()

                    if (
                        job.simulate_transient_failures > 0
                        and job.retry_count < job.simulate_transient_failures
                        and (job.simulate_stage or "EXTRACTING") == "EXTRACTING"
                    ):
                        raise TransientStageError(
                            stage="EXTRACTING",
                            message=f"Simulated transient extraction failure on attempt {attempt_num}",
                        )

                    extraction = extract_document_bytes(
                        data=raw_bytes,
                        mime_type=doc.mime_type,
                        filename=doc.original_filename,
                        max_pages=settings.MAX_PDF_PAGES,
                    )

                    _clear_extraction_artifacts(session, doc.id)
                    doc.page_count = extraction.page_count
                    doc.document_type = extraction.document_type
                    doc.structured_data_json = extraction.structured_data

                    for pg in extraction.pages:
                        session.add(
                            DocumentPage(
                                document_id=doc.id,
                                firm_id=doc.firm_id,
                                client_workspace_id=doc.client_workspace_id,
                                page_number=pg.page_number,
                                extraction_method=pg.extraction_method,
                                ocr_invoked=pg.ocr_invoked,
                                ocr_engine=pg.ocr_engine,
                                ocr_confidence=pg.ocr_confidence,
                                page_width=pg.page_width,
                                page_height=pg.page_height,
                                rotation_applied=pg.rotation_applied,
                                raw_text=pg.raw_text,
                                normalized_text=pg.normalized_text,
                                blocks_json=pg.blocks,
                                tables_json=pg.tables,
                            )
                        )

                    for warn in extraction.warnings:
                        session.add(
                            ExtractionWarning(
                                document_id=doc.id,
                                firm_id=doc.firm_id,
                                client_workspace_id=doc.client_workspace_id,
                                page_number=warn.page_number,
                                warning_type=warn.warning_type,
                                severity=warn.severity,
                                message=warn.message,
                                source_text=warn.source_text,
                                bbox_json=warn.bbox_json,
                            )
                        )

                    for inv_data in extraction.invoices:
                        inv_row = Invoice(
                            document_id=doc.id,
                            firm_id=doc.firm_id,
                            client_workspace_id=doc.client_workspace_id,
                            document_subtype=inv_data.document_subtype,
                            vendor_name=inv_data.vendor_name,
                            vendor_gstin=inv_data.vendor_gstin,
                            manufacturer_name=inv_data.manufacturer_name,
                            manufacturer_gstin=inv_data.manufacturer_gstin,
                            bill_to_name=inv_data.bill_to_name,
                            bill_to_gstin=inv_data.bill_to_gstin,
                            invoice_number=inv_data.invoice_number,
                            reference_number=inv_data.reference_number,
                            invoice_date=inv_data.invoice_date,
                            currency=inv_data.currency,
                            subtotal_amount=inv_data.subtotal_amount,
                            tax_amount=inv_data.tax_amount,
                            displayed_total=inv_data.displayed_total,
                            calculated_line_total=inv_data.calculated_line_total,
                            total_mismatch_flag=inv_data.total_mismatch_flag,
                            provenance_json=inv_data.provenance_json,
                        )
                        session.add(inv_row)
                        session.flush()
                        for li in inv_data.line_items:
                            session.add(
                                InvoiceLineItem(
                                    invoice_id=inv_row.id,
                                    document_id=doc.id,
                                    firm_id=doc.firm_id,
                                    client_workspace_id=doc.client_workspace_id,
                                    page_number=li.page_number,
                                    row_index=li.row_index,
                                    sku=li.sku,
                                    description=li.description,
                                    hsn=li.hsn,
                                    quantity=li.quantity,
                                    unit=li.unit,
                                    unit_price=li.unit_price,
                                    tax_rate=li.tax_rate,
                                    amount=li.amount,
                                    source_text=li.source_text,
                                    bbox_json=li.bbox_json,
                                )
                            )
                    session.commit()

                    # ---------------- STAGE 2: INDEXING ----------------
                    doc.detailed_stage = ProcessingStage.INDEXING
                    job.detailed_stage = ProcessingStage.INDEXING
                    session.commit()

                    if (
                        job.simulate_transient_failures > 0
                        and job.retry_count < job.simulate_transient_failures
                        and job.simulate_stage == "INDEXING"
                    ):
                        raise TransientStageError(
                            stage="INDEXING",
                            message=f"Simulated transient indexing failure on attempt {attempt_num}",
                        )

                    chunks = build_document_chunks(
                        filename=doc.original_filename,
                        doc_type=extraction.document_type,
                        pages=extraction.pages,
                    )
                    texts = [c.content for c in chunks]
                    vectors = embedding_service.embed_texts(texts) if texts else []

                    _clear_indexing_artifacts(session, doc.id)
                    for idx_c, c in enumerate(chunks):
                        session.add(
                            DocumentChunk(
                                document_id=doc.id,
                                firm_id=doc.firm_id,
                                client_workspace_id=doc.client_workspace_id,
                                page_number=c.page_number,
                                chunk_index=c.chunk_index,
                                section_heading=c.section_heading,
                                clause_title=c.clause_title,
                                parent_context=c.parent_context,
                                content=c.content,
                                token_count=c.token_count,
                                bbox_json=c.bbox_json,
                                embedding=vectors[idx_c] if idx_c < len(vectors) else None,
                                metadata_json=c.metadata_json,
                            )
                        )

                    # Atomic READY transition + workspace index_version increment (invalidates stale cache!)
                    workspace = session.get(ClientWorkspace, doc.client_workspace_id)
                    if workspace:
                        workspace.index_version += 1
                        doc.index_version = workspace.index_version

                    doc.status = DocumentStatus.READY
                    doc.detailed_stage = ProcessingStage.READY
                    job.status = DocumentStatus.READY
                    job.detailed_stage = ProcessingStage.READY
                    job.finished_at = _utcnow()
                    attempt_history.append({
                        "attempt": attempt_num,
                        "status": "SUCCEEDED",
                        "stage": "READY",
                        "timestamp": _utcnow().isoformat(),
                    })
                    job.attempt_history_json = list(attempt_history)
                    session.commit()
                    session.refresh(job)
                    return job

                except (TransientStageError, EmbeddingStageError) as exc:
                    stage = getattr(exc, "stage", "INDEXING")
                    msg = str(exc)
                    attempt_history.append({
                        "attempt": attempt_num,
                        "status": "FAILED_TRANSIENT",
                        "stage": stage,
                        "error": msg,
                        "timestamp": _utcnow().isoformat(),
                    })
                    job.attempt_history_json = list(attempt_history)

                    if job.retry_count < job.max_retries:
                        job.retry_count += 1
                        session.commit()
                        if sleep_backoff:
                            delay = min(10.0, settings.JOB_RETRY_BACKOFF_BASE_SECONDS * (2 ** (job.retry_count - 1)) * 0.15)
                            time.sleep(delay)
                        continue
                    else:
                        fail_stage = (
                            ProcessingStage.FAILED_EXTRACTION
                            if stage == "EXTRACTING"
                            else ProcessingStage.FAILED_INDEXING
                        )
                        doc.status = DocumentStatus.FAILED
                        doc.detailed_stage = fail_stage
                        doc.failure_stage = stage
                        doc.error_code = "MAX_RETRIES_EXCEEDED"
                        doc.error_message = msg
                        job.status = DocumentStatus.FAILED
                        job.detailed_stage = fail_stage
                        job.failure_stage = stage
                        job.error_message = msg
                        job.finished_at = _utcnow()
                        session.commit()
                        session.refresh(job)
                        return job

                except ExtractionStageError as exc:
                    attempt_history.append({
                        "attempt": attempt_num,
                        "status": "FAILED_PERMANENT",
                        "stage": exc.stage,
                        "code": exc.code,
                        "error": exc.message,
                        "timestamp": _utcnow().isoformat(),
                    })
                    job.attempt_history_json = list(attempt_history)
                    doc.status = DocumentStatus.FAILED
                    doc.detailed_stage = ProcessingStage.FAILED_EXTRACTION
                    doc.failure_stage = exc.stage
                    doc.error_code = exc.code
                    doc.error_message = exc.message
                    job.status = DocumentStatus.FAILED
                    job.detailed_stage = ProcessingStage.FAILED_EXTRACTION
                    job.failure_stage = exc.stage
                    job.error_message = exc.message
                    job.finished_at = _utcnow()
                    session.commit()
                    session.refresh(job)
                    return job

                except Exception as exc:
                    logger.exception("Unexpected failure processing job %s", job_id)
                    stage = doc.detailed_stage.value if doc.detailed_stage else "INDEXING"
                    fail_stage = (
                        ProcessingStage.FAILED_EXTRACTION
                        if stage == "EXTRACTING"
                        else ProcessingStage.FAILED_INDEXING
                    )
                    attempt_history.append({
                        "attempt": attempt_num,
                        "status": "FAILED_UNEXPECTED",
                        "stage": stage,
                        "error": str(exc),
                        "timestamp": _utcnow().isoformat(),
                    })
                    job.attempt_history_json = list(attempt_history)
                    doc.status = DocumentStatus.FAILED
                    doc.detailed_stage = fail_stage
                    doc.failure_stage = stage
                    doc.error_code = "PROCESSING_ERROR"
                    doc.error_message = str(exc)
                    job.status = DocumentStatus.FAILED
                    job.detailed_stage = fail_stage
                    job.failure_stage = stage
                    job.error_message = str(exc)
                    job.finished_at = _utcnow()
                    session.commit()
                    session.refresh(job)
                    return job
        finally:
            if acquired:
                firm_limiter.release(doc.firm_id)
    finally:
        if owns_session:
            session.close()
