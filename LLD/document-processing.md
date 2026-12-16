# Document Processing & Selective OCR Pipeline

## 1. Job State Machine

```mermaid
stateDiagram-v2
    [*] --> QUEUED
    QUEUED --> EXTRACTING : Worker picks up job
    EXTRACTING --> INDEXING : Pages, tables, invoices & warnings saved
    INDEXING --> READY : Chunks & embeddings saved + index_version++
    EXTRACTING --> EXTRACTING : Transient error (retry_count < max_retries)
    INDEXING --> INDEXING : Transient error (retry_count < max_retries)
    EXTRACTING --> FAILED_EXTRACTION : Corrupt PDF / OCR failure / retries exhausted
    INDEXING --> FAILED_INDEXING : Embedding/indexing retries exhausted
    FAILED_EXTRACTION --> QUEUED : Manual / API retry
    FAILED_INDEXING --> QUEUED : Manual / API retry
```

## 2. Selective OCR Decision Flow
1. For PDFs, `PyMuPDF` inspects embedded selectable text per page and `pdfplumber` extracts structured tables with cell bounding boxes.
2. If normalized embedded text >= `OCR_MIN_TEXT_CHARS_PER_PAGE` (default 80 chars), the page is transcribed directly (`ocr_invoked=false`) — no unnecessary OCR.
3. If text is absent/sparse or the upload is PNG/JPEG, the page is rendered at 200 DPI, contrast-normalized via Pillow, and passed to OCR (`tesseract` when installed, or `rapidocr-onnxruntime` fallback).
4. Orientation detection automatically tests 90°/270°/180° rotations if landscape aspect or low word score suggests a rotated scan, storing `rotation_applied`.
5. Low-confidence or handwritten/ambiguous regions generate `ExtractionWarning` records without fabricating content.

## 3. Invoice Extraction & Reconciliation Rules
- Keeps `vendor/supplier`, `manufacturer`, and `bill_to` strictly separate (never infers manufacturer from supplier).
- Missing numeric quantities/prices/amounts stay `null` in JSON; `0` is recorded only for an explicit zero.
- `calculated_line_total` is computed independently from line items and compared to `subtotal_amount` / `displayed_total`. Any discrepancy flags `total_mismatch_flag=true` and records an `invoice_total_mismatch` warning without mutating either number.
