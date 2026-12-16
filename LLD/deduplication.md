# Deduplication, Retries & Idempotency

## 1. Content-Based Workspace-Scoped Deduplication
- Upon upload, Practice Desk computes `sha256(raw_bytes)`.
- Uniqueness is enforced at database level: `UNIQUE(client_workspace_id, sha256)`.
- **Identical bytes in the same workspace**: returns `deduplicated: true` and reuses the existing `Document` without creating duplicate searchable records or chunks.
- **Same filename + different bytes**: produces a distinct SHA-256 and creates a new `Document` and processing job.
- **Identical bytes in different workspaces/firms**: allowed and completely isolated per workspace.

## 2. Idempotent Stage Execution
- Before inserting `DocumentPage`, `ExtractionWarning`, `Invoice`, or `InvoiceLineItem` rows during `EXTRACTING`, `_clear_extraction_artifacts(db, document_id)` deletes any prior partial rows for that `document_id`.
- Before inserting `DocumentChunk` rows during `INDEXING`, `_clear_indexing_artifacts(db, document_id)` deletes any prior partial chunks for that `document_id`.
- Therefore, retries or manual re-runs never produce duplicate pages, line items, or vector chunks.

## 3. Retry Policy & Persistence
- Finite retries up to `JOB_MAX_RETRIES` (default 3) with exponential backoff (`JOB_RETRY_BACKOFF_BASE_SECONDS * 2^(retry-1)`).
- Every attempt is recorded in `document_jobs.attempt_history_json` with stage, timestamp, and error details.
- **Restart behavior**: `Document`, `DocumentJob`, and original object storage bytes are persisted before job dispatch. In Celery+Redis mode (`acks_late=True`), a worker restart re-delivers unacknowledged jobs, and idempotent stage cleanup ensures safe re-execution.
