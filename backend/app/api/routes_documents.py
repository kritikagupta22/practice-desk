import hashlib
import io
import json
from typing import Optional
import pymupdf as fitz
from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session, joinedload
from app.core.config import get_settings
from app.core.database import get_db
from app.core.deps import WorkspaceContext, get_current_user, require_workspace_access
from app.models.auth import User
from app.models.documents import (
    Document,
    DocumentJob,
    DocumentPage,
    DocumentStatus,
    ExtractionWarning,
    Invoice,
    ProcessingStage,
)
from app.schemas.documents import (
    BatchUploadResponse,
    DocumentExtractionResponse,
    DocumentJobOut,
    DocumentOut,
    DocumentPageOut,
    ExtractionWarningOut,
    InvoiceOut,
    RetryDocumentRequest,
    UploadItemResult,
)
from app.services.storage import build_storage_key, get_storage_backend, sanitize_filename
from app.worker.tasks import enqueue_document_job

router = APIRouter(tags=["Documents & Extraction"])

ALLOWED_MIME_TYPES = {
    "application/pdf",
    "image/png",
    "image/jpeg",
}

EXTENSION_TO_MIME = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}


def _detect_verified_mime(filename: str, claimed_mime: Optional[str], raw_bytes: bytes) -> str:
    if len(raw_bytes) == 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"File '{filename}' is empty (0 bytes)")

    ext = ""
    if "." in (filename or ""):
        ext = "." + filename.rsplit(".", 1)[-1].lower()

    if raw_bytes.startswith(b"%PDF-"):
        magic_mime = "application/pdf"
    elif raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        magic_mime = "image/png"
    elif raw_bytes.startswith(b"\xff\xd8\xff"):
        magic_mime = "image/jpeg"
    else:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Unsupported or invalid file content for '{filename}'. Only valid PDF, PNG, and JPEG files are accepted.",
        )

    ext_mime = EXTENSION_TO_MIME.get(ext)
    if ext_mime and ext_mime != magic_mime:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"File extension '{ext}' does not match detected content type '{magic_mime}' for '{filename}'.",
        )
    if claimed_mime and claimed_mime in ALLOWED_MIME_TYPES and claimed_mime != magic_mime:
        if not (claimed_mime == "application/octet-stream"):
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail=f"Claimed MIME type '{claimed_mime}' does not match file signature '{magic_mime}'.",
            )
    return magic_mime


def _load_authorized_document(
    document_id: str,
    current_user: User,
    db: Session,
) -> tuple[Document, WorkspaceContext]:
    doc = db.get(Document, document_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    ctx = require_workspace_access(doc.client_workspace_id, current_user, db)
    if doc.firm_id != ctx.firm.id or doc.client_workspace_id != ctx.workspace.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    return doc, ctx


@router.post(
    "/clients/{client_id}/documents",
    response_model=BatchUploadResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def upload_documents(
    client_id: str,
    files: list[UploadFile] = File(...),
    simulate_transient_failures: int = Form(0),
    simulate_stage: Optional[str] = Form(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ctx = require_workspace_access(client_id, current_user, db)
    settings = get_settings()

    if not files:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="At least one file must be uploaded")
    if len(files) > settings.MAX_BATCH_FILES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Batch size {len(files)} exceeds MAX_BATCH_FILES ({settings.MAX_BATCH_FILES})",
        )

    existing_count = (
        db.query(Document)
        .filter(
            Document.firm_id == ctx.firm.id,
            Document.client_workspace_id == ctx.workspace.id,
        )
        .count()
    )

    storage = get_storage_backend()
    results: list[UploadItemResult] = []
    uploaded_count = 0
    dedup_count = 0
    jobs_to_enqueue: list[tuple[str, str]] = []

    for up in files:
        raw_bytes = await up.read()
        orig_name = up.filename or "document"
        if len(raw_bytes) > settings.MAX_UPLOAD_FILE_SIZE_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"File '{orig_name}' ({len(raw_bytes)} bytes) exceeds max limit of {settings.MAX_UPLOAD_FILE_SIZE_BYTES} bytes",
            )

        mime_type = _detect_verified_mime(orig_name, up.content_type, raw_bytes)
        sha256 = hashlib.sha256(raw_bytes).hexdigest()

        # Content-based workspace-scoped deduplication: client_workspace_id + sha256
        existing_doc = (
            db.query(Document)
            .filter(
                Document.firm_id == ctx.firm.id,
                Document.client_workspace_id == ctx.workspace.id,
                Document.sha256 == sha256,
            )
            .first()
        )
        if existing_doc:
            latest_job = (
                db.query(DocumentJob)
                .filter(DocumentJob.document_id == existing_doc.id)
                .order_by(DocumentJob.created_at.desc())
                .first()
            )
            dedup_count += 1
            results.append(
                UploadItemResult(
                    document=DocumentOut.model_validate(existing_doc),
                    job=DocumentJobOut.model_validate(latest_job) if latest_job else None,
                    deduplicated=True,
                    message=f"Exact byte match (sha256={sha256[:12]}...) already exists in workspace; reused existing document '{existing_doc.original_filename}'.",
                )
            )
            continue

        if existing_count + uploaded_count >= settings.MAX_DOCUMENTS_PER_WORKSPACE:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Workspace document limit ({settings.MAX_DOCUMENTS_PER_WORKSPACE}) reached",
            )

        safe_name = sanitize_filename(orig_name)
        storage_key = build_storage_key(ctx.firm.id, ctx.workspace.id, sha256, safe_name)
        storage.put_bytes(storage_key, raw_bytes, content_type=mime_type)

        doc = Document(
            firm_id=ctx.firm.id,
            client_workspace_id=ctx.workspace.id,
            uploaded_by_user_id=current_user.id,
            original_filename=orig_name[:500],
            safe_filename=safe_name,
            storage_key=storage_key,
            mime_type=mime_type,
            file_size_bytes=len(raw_bytes),
            sha256=sha256,
            status=DocumentStatus.QUEUED,
            detailed_stage=ProcessingStage.QUEUED,
        )
        db.add(doc)
        db.flush()

        job = DocumentJob(
            document_id=doc.id,
            firm_id=ctx.firm.id,
            client_workspace_id=ctx.workspace.id,
            status=DocumentStatus.QUEUED,
            detailed_stage=ProcessingStage.QUEUED,
            max_retries=settings.JOB_MAX_RETRIES,
            simulate_transient_failures=max(0, min(simulate_transient_failures, 5)),
            simulate_stage=simulate_stage if simulate_stage in ("EXTRACTING", "INDEXING") else None,
        )
        db.add(job)
        db.flush()
        jobs_to_enqueue.append((job.id, ctx.firm.id))
        uploaded_count += 1
        results.append(
            UploadItemResult(
                document=DocumentOut.model_validate(doc),
                job=DocumentJobOut.model_validate(job),
                deduplicated=False,
                message="Queued for asynchronous extraction and indexing",
            )
        )

    db.commit()

    # Dispatch background workers AFTER DB commit so workers see committed rows
    for job_id, firm_id in jobs_to_enqueue:
        task_ref = enqueue_document_job(job_id, firm_id)
        job_row = db.get(DocumentJob, job_id)
        if job_row:
            job_row.celery_task_id = task_ref
    if jobs_to_enqueue:
        db.commit()

    return BatchUploadResponse(
        firm_id=ctx.firm.id,
        client_workspace_id=ctx.workspace.id,
        uploaded_count=uploaded_count,
        deduplicated_count=dedup_count,
        results=results,
    )


@router.get("/clients/{client_id}/documents", response_model=list[DocumentOut])
def list_workspace_documents(
    client_id: str,
    status_filter: Optional[DocumentStatus] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ctx = require_workspace_access(client_id, current_user, db)
    q = db.query(Document).filter(
        Document.firm_id == ctx.firm.id,
        Document.client_workspace_id == ctx.workspace.id,
    )
    if status_filter:
        q = q.filter(Document.status == status_filter)
    docs = q.order_by(Document.created_at.desc()).all()
    return [DocumentOut.model_validate(d) for d in docs]


@router.get("/documents/{document_id}", response_model=DocumentOut)
def get_document(
    document_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    doc, _ = _load_authorized_document(document_id, current_user, db)
    return DocumentOut.model_validate(doc)


@router.get("/documents/{document_id}/status")
def get_document_status(
    document_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    doc, _ = _load_authorized_document(document_id, current_user, db)
    jobs = (
        db.query(DocumentJob)
        .filter(
            DocumentJob.document_id == doc.id,
            DocumentJob.firm_id == doc.firm_id,
            DocumentJob.client_workspace_id == doc.client_workspace_id,
        )
        .order_by(DocumentJob.created_at.desc())
        .all()
    )
    return {
        "document": DocumentOut.model_validate(doc),
        "latest_job": DocumentJobOut.model_validate(jobs[0]) if jobs else None,
        "jobs": [DocumentJobOut.model_validate(j) for j in jobs],
    }


@router.get("/documents/{document_id}/extraction", response_model=DocumentExtractionResponse)
def get_document_extraction(
    document_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    doc, _ = _load_authorized_document(document_id, current_user, db)
    pages = (
        db.query(DocumentPage)
        .filter(
            DocumentPage.document_id == doc.id,
            DocumentPage.firm_id == doc.firm_id,
            DocumentPage.client_workspace_id == doc.client_workspace_id,
        )
        .order_by(DocumentPage.page_number.asc())
        .all()
    )
    warnings = (
        db.query(ExtractionWarning)
        .filter(
            ExtractionWarning.document_id == doc.id,
            ExtractionWarning.firm_id == doc.firm_id,
            ExtractionWarning.client_workspace_id == doc.client_workspace_id,
        )
        .order_by(ExtractionWarning.page_number.asc())
        .all()
    )
    invoices = (
        db.query(Invoice)
        .options(joinedload(Invoice.line_items))
        .filter(
            Invoice.document_id == doc.id,
            Invoice.firm_id == doc.firm_id,
            Invoice.client_workspace_id == doc.client_workspace_id,
        )
        .all()
    )
    return DocumentExtractionResponse(
        document=DocumentOut.model_validate(doc),
        pages=[DocumentPageOut.model_validate(p) for p in pages],
        warnings=[ExtractionWarningOut.model_validate(w) for w in warnings],
        invoices=[InvoiceOut.model_validate(inv) for inv in invoices],
        structured_data=doc.structured_data_json,
    )


@router.get("/documents/{document_id}/export")
def export_document_json(
    document_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    extraction = get_document_extraction(document_id, current_user, db)
    payload = {
        "schema_version": "practice-desk.extraction.v1",
        "document": extraction.document.model_dump(mode="json"),
        "warnings": [w.model_dump(mode="json") for w in extraction.warnings],
        "invoices": [inv.model_dump(mode="json") for inv in extraction.invoices],
        "structured_data": extraction.structured_data,
        "pages": [
            {
                "page_number": p.page_number,
                "extraction_method": p.extraction_method,
                "ocr_invoked": p.ocr_invoked,
                "ocr_engine": p.ocr_engine,
                "ocr_confidence": p.ocr_confidence,
                "rotation_applied": p.rotation_applied,
                "normalized_text": p.normalized_text,
                "tables": p.tables_json,
                "blocks": p.blocks_json,
            }
            for p in extraction.pages
        ],
    }
    safe_export_name = f"{sanitize_filename(extraction.document.original_filename)}.extraction.json"
    return JSONResponse(
        content=payload,
        headers={"Content-Disposition": f'attachment; filename="{safe_export_name}"'},
    )


@router.get("/documents/{document_id}/file")
def download_document_file(
    document_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    doc, _ = _load_authorized_document(document_id, current_user, db)
    storage = get_storage_backend()
    try:
        raw_bytes = storage.get_bytes(doc.storage_key)
    except FileNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Stored file not found")
    return Response(
        content=raw_bytes,
        media_type=doc.mime_type,
        headers={"Content-Disposition": f'inline; filename="{doc.safe_filename}"'},
    )


@router.get("/documents/{document_id}/pages/{page_number}/image")
def render_document_page_image(
    document_id: str,
    page_number: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    doc, _ = _load_authorized_document(document_id, current_user, db)
    storage = get_storage_backend()
    try:
        raw_bytes = storage.get_bytes(doc.storage_key)
    except FileNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Stored file not found")

    if doc.mime_type == "application/pdf":
        try:
            pdf = fitz.open(stream=raw_bytes, filetype="pdf")
            if page_number < 1 or page_number > pdf.page_count:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Page number out of range")
            pix = pdf[page_number - 1].get_pixmap(dpi=150)
            png_bytes = pix.tobytes("png")
            pdf.close()
            return Response(content=png_bytes, media_type="image/png")
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=f"Unable to render PDF page: {exc}")
    else:
        if page_number != 1:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image documents have only page 1")
        return Response(content=raw_bytes, media_type=doc.mime_type)


@router.post("/documents/{document_id}/retry", response_model=DocumentJobOut, status_code=status.HTTP_202_ACCEPTED)
def retry_document(
    document_id: str,
    payload: Optional[RetryDocumentRequest] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    doc, ctx = _load_authorized_document(document_id, current_user, db)
    settings = get_settings()
    req = payload or RetryDocumentRequest()

    doc.status = DocumentStatus.QUEUED
    doc.detailed_stage = ProcessingStage.QUEUED
    doc.failure_stage = None
    doc.error_code = None
    doc.error_message = None

    job = DocumentJob(
        document_id=doc.id,
        firm_id=ctx.firm.id,
        client_workspace_id=ctx.workspace.id,
        status=DocumentStatus.QUEUED,
        detailed_stage=ProcessingStage.QUEUED,
        max_retries=settings.JOB_MAX_RETRIES,
        simulate_transient_failures=max(0, min(req.simulate_transient_failures, 5)),
        simulate_stage=req.simulate_stage if req.simulate_stage in ("EXTRACTING", "INDEXING") else None,
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    task_ref = enqueue_document_job(job.id, ctx.firm.id)
    job.celery_task_id = task_ref
    db.commit()
    db.refresh(job)
    return DocumentJobOut.model_validate(job)
