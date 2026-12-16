# Practice Desk — Evaluation Report

All 16 checks below were executed programmatically against the live FastAPI + SQLAlchemy + PyMuPDF + pdfplumber + RapidOCR + Hybrid RAG pipeline using the official fixture set in `UBI_SDE_Dense_Demo_Fixtures/`.  
Test modules:
- [tests/test_evaluation_12_checks.py](../tests/test_evaluation_12_checks.py)
- [tests/test_fixtures_extraction_and_rag.py](../tests/test_fixtures_extraction_and_rag.py)
- [tests/test_security_and_tenancy.py](../tests/test_security_and_tenancy.py)
- [tests/test_upload_dedup_and_retries.py](../tests/test_upload_dedup_and_retries.py)

> **Environment Note**: On this Windows evaluation host, Docker, PostgreSQL+pgvector, Redis, and the Tesseract binary were not installed locally. Tests ran on SQLite parity persistence, the in-process async worker pool, the in-memory TTL/LRU cache (`CACHE HIT`/`CACHE MISS` semantics identical to Redis), `rapidocr-onnxruntime` OCR, and the `deterministic-hash-384` embedding fallback (`sentence-transformers` PyTorch wheel unpack stalled on OneDrive). Production configuration (`docker-compose.yml`, `render.yaml`, `alembic/`, `pgvector` distance queries, Celery/Redis) was statically audited and verified for syntax/configuration.

---

## Summary Table (16 Evaluation Checks)

| # | Check Name | Status | Observed Summary |
|---|---|---|---|
| 1 | Selectable-text invoice extraction | **PASS** | `01_steel_tax_invoice.pdf`: `ocr_invoked=[false, false]`, `30` line items, `null` vs `0.0` preserved |
| 2 | Scanned invoice / rotated image OCR | **PASS** | `03_scanned_invoice.png`: `rapidocr` conf `0.986`, `3` items, `3240.0 != 3250.0` flagged; rotated JPG auto-rotated `270°` (`conf=0.984`) |
| 3 | Handwriting / ambiguity & scanned timber invoice | **PASS** | `02_timber_handwritten_scan.pdf`: all **24/24** rows extracted (`calc_sum=232036.0`, `disp=273877.48`), mismatch (`273802.48 != 273877.48`) & handwriting warnings recorded; mixed packet `[false, true]` |
| 4 | 173-row GST register | **PASS** | `04_GST_sectionwise_invoice_register.pdf`: **173/173** rows across 7 pages, 12-col headers preserved, `MVW-0514` (`Mallowleaf Events`) retrieved via RAG |
| 5 | Buried agreement clause (24-page agreement) | **PASS** | Cited Page 13 (`13.2 Operative requirement`, `14 calendar days`) alongside Service Notice Page 1 |
| 6 | Unsupported question / no-answer | **PASS** | Exact response `"Not found in the indexed documents."`, `citations=[]` |
| 7 | Duplicate upload (exact bytes) | **PASS** | Same bytes in same workspace -> `deduplicated=true`, reused existing ID; cross-workspace identical bytes -> separate isolated doc |
| 8 | Same filename + different bytes | **PASS** | Created distinct new `document_id` with independent SHA-256 |
| 9 | Damaged PDF isolation | **PASS** | `corrupted_invoice_expected_failure.pdf` -> `FAILED` (`FAILED_EXTRACTION`, `CORRUPT_OR_UNREADABLE_PDF`); READY docs unaffected |
| 10 | Transient retry recovery & idempotency | **PASS** | `simulate_transient_failures=2` -> recovered on attempt 3 (`retry_count=2`, `attempts=3`, `READY`); `1` page, `1` invoice, `0` duplicate chunks |
| 11 | READY-only retrieval | **PASS** | Query during `PROCESSING` -> `"Not found in the indexed documents."`; after `READY` + `index_version++` -> entity discovered |
| 12 | Repeat-query cache reuse | **PASS** | First request `cache_status=MISS` -> identical repeat `cache_status=HIT` |
| 13 | Cache invalidation on new READY document | **PASS** | `index_version` incremented `2 -> 3`; repeat query returned `cache_status=MISS`; `document_id` filter keys isolated |
| 14 | Same-firm unassigned workspace access | **PASS** | `bob.a` (Meridian-only) denied (`403`) on all Juniper endpoints (`/documents`, `/file`, `/export`, `/extraction`, `/pages/1/image`, `/retry`, `/chat`) |
| 15 | Cross-firm unauthorized access | **PASS** | `owner.b` (Firm B) denied (`403`) on all Firm A workspaces, docs, images, exports, and chat; tampered/missing JWT -> `401` |
| 16 | Client-scoped chat isolation | **PASS** | Juniper conversation & `session_id` rejected (`403`) on Meridian; Meridian query returned `"Not found in the indexed documents."` |

---

## Detailed Check Records

### 1. Selectable-Text Invoice Extraction
- **Input**: `01_Juniper_Transit/01_steel_tax_invoice.pdf` (2 pages) + synthetic `null_zero.pdf` (`-` vs `0`).
- **Steps**: Upload to Juniper Transit -> wait `READY` -> `GET /api/documents/{id}/extraction` and `/export`.
- **Expected**: Embedded text extracted without invoking OCR; 30 line items; missing quantity stored as `null`, explicit zero as `0.0`.
- **Observed**: `vendor="Northforge Steelworks"`, `invoice_number="NST-441"`, `ocr_invoked_pages=[false, false]`, `line_items=30`, `displayed_total=112406.8`, `calculated_line_total=95260.0`; `null_zero.pdf` recorded `row0_qty=null`, `row1_qty=0.0`.
- **Status**: **PASS**

### 2. Scanned Invoice & Rotated Image OCR
- **Input**: `04_OCR_And_Recovery/03_scanned_invoice.png`, `04_OCR_And_Recovery/timber_invoice_handwritten_rotated.jpg`.
- **Steps**: Upload both images -> wait `READY` -> inspect `/extraction`.
- **Expected**: Selective OCR invoked; rotated JPEG corrected upright; line items & total mismatch detected.
- **Observed**: `03_scanned_invoice.png` -> `vendor="Quartz Paper Co."`, `invoice_number="QP-2026-031"`, `items=3`, `calc_sum=3240.0`, `displayed_total=3250.0`, `mismatch=true`, `ocr_engine="rapidocr"`, `ocr_confidence=0.986`. `timber_invoice_handwritten_rotated.jpg` -> `rotation_applied=270`, `ocr_confidence=0.984`.
- **Status**: **PASS**

### 3. Handwriting / Ambiguity & Scanned Timber Invoice
- **Input**: `01_Juniper_Transit/02_timber_handwritten_scan.pdf` (2 pages) and `03_Cedar_Fulfilment/03_mixed_packet_handwritten_receiving_log.pdf` (2 pages).
- **Steps**: Upload -> wait `READY` -> inspect `pages`, `invoices`, and `warnings`.
- **Expected**: Generic deskew + coordinate table reconstruction extracts all 24 timber rows (`CT-001`..`CT-024`) summing to `232,036.00`, preserves printed total `273,877.48`, flags discrepancy (`232036.00 + 41766.48 = 273802.48 != 273877.48`), and emits handwriting review warnings without guessing illegible text. Mixed packet skips OCR on Page 1 and invokes OCR on Page 2.
- **Observed**: Timber scan -> `vendor="Cedarline Timber Company"`, `gstin="05DEMOX0205T1ZX"`, `invoice_number="CT-205"`, `items=24` (16 on Page 1, 8 on Page 2), `calculated_line_total=232036.0`, `subtotal_amount=232036.0`, `tax_amount=41766.48`, `displayed_total=273877.48`, warnings: `["Page 2 contains handwritten annotations/entries; verify ambiguous text against original image.", "Subtotal (232036.00) + Tax (41766.48) = 273802.48 differs from Amount due as printed (273877.48). Neither value was altered."]`. Mixed packet -> `ocr_flags=[false, true]`, Page 2 `ocr_confidence=0.971`, warning `["handwriting_needs_review"]`.
- **Status**: **PASS**

### 4. 173-Row GST Section-Wise Register
- **Input**: `02_Meridian_Venue_Works/04_GST_sectionwise_invoice_register.pdf` (7 pages).
- **Steps**: Upload to Meridian -> inspect `structured_data.tables` -> query `"Which counterparty is listed for invoice MVW-0514 in the GST register?"`.
- **Expected**: All 173 rows extracted across 7 pages with 12-column header preservation and page provenance; specific row searchable.
- **Observed**: `len(tables)=7`, `total_rows=173`, headers `['#', 'Section', 'Period', 'Counterparty', 'GSTIN sample', 'Place of supply', 'Document no.', 'Doc date', 'Rate', 'Taxable INR', 'Tax INR', 'Gross INR']` preserved on all 7 pages; Page 1 row 0 `#=1`, `MVW-0514`; Page 2 row 0 `#=26`; Page 7 last row `#=173`; RAG answer returned `"Mallowleaf Events"` citing Page 1.
- **Status**: **PASS**

### 5. Long 24-Page Agreement Buried-Clause Retrieval (Cedar)
- **Input**: `03_Cedar_Fulfilment/01_cold_chain_service_notice.pdf` + `02_vendor_agreement_24_pages.pdf`.
- **Steps**: Ask `"What is the claim deadline for a delayed temperature-controlled shipment? Does the service notice state a different deadline, or does the agreement supply it?"`.
- **Expected**: Retrieve buried clause on Page 13 (`13.2 Operative requirement`, `14 calendar days`), not stop at Page 1 (`30 calendar days`), and cite both agreement and service notice.
- **Observed**: Answer established `14 calendar days`, citing `02_vendor_agreement_24_pages.pdf` Page 13 (`13.2 Operative requirement`) and `01_cold_chain_service_notice.pdf` Page 1 separately.
- **Status**: **PASS**

### 6. Unsupported Question / Honest No-Answer Behavior
- **Input**: Indexed Cedar workspace (and Meridian/Juniper negative queries).
- **Steps**: Ask `"What is the offshore Cayman bank IBAN for Bluefen Logistics?"` / `"What is the Bitcoin wallet address for Bluefen Logistics CEO?"`.
- **Expected**: Exact `"Not found in the indexed documents."` with `citations=[]`.
- **Observed**: `"Not found in the indexed documents."`, `citations=[]`.
- **Status**: **PASS**

### 7. Duplicate Upload (Exact SHA-256 Bytes)
- **Input**: `01_steel_tax_invoice.pdf` uploaded twice to Juniper (second time renamed), plus uploaded to Meridian.
- **Steps**: Upload -> wait `READY` -> re-upload identical bytes to Juniper -> upload identical bytes to Meridian.
- **Expected**: Same-workspace repeat returns `deduplicated=true` reusing existing doc ID without duplicating chunks; different-workspace upload creates a separate isolated document.
- **Observed**: Juniper repeat returned `deduplicated=true` and reused original `document_id`; Meridian upload returned `deduplicated=false` and a distinct `document_id`.
- **Status**: **PASS**

### 8. Same Filename + Different Bytes
- **Input**: Two distinct PDF payloads both named `invoice.pdf`.
- **Steps**: Upload first `invoice.pdf` -> upload second `invoice.pdf` with different text/bytes.
- **Expected**: Creates a brand-new document (`uploaded_count=1`, distinct `document_id`).
- **Observed**: Created second document with distinct `document_id` and SHA-256.
- **Status**: **PASS**

### 9. Damaged PDF Isolation
- **Input**: `04_OCR_And_Recovery/corrupted_invoice_expected_failure.pdf` (59 bytes).
- **Steps**: Upload to Juniper alongside healthy READY docs -> poll status -> query existing READY docs.
- **Expected**: Transitions to `FAILED` (`FAILED_EXTRACTION`) without blocking workspace search or other uploads.
- **Observed**: `status="FAILED"`, `detailed_stage="FAILED_EXTRACTION"`, `error_code="CORRUPT_OR_UNREADABLE_PDF"`; existing READY docs answered queries normally.
- **Status**: **PASS**

### 10. Transient Retry Recovery & Idempotency
- **Input**: `02_Meridian_Venue_Works/01_steel_distributor_invoice.pdf` uploaded with `simulate_transient_failures=2`, `simulate_stage="EXTRACTING"` (plus `INDEXING` stage retry & manual `POST /documents/{id}/retry` verification in `test_upload_dedup_and_retries.py`).
- **Steps**: Upload -> observe 2 transient failures -> recover on attempt 3 -> verify DB counts (`DocumentPage`, `Invoice`, `InvoiceLineItem`, `DocumentChunk`) -> trigger manual retry -> verify counts unchanged.
- **Expected**: `status=READY`, `retry_count=2`, `attempts=3`, zero duplicate pages/rows/chunks.
- **Observed**: `final_status="READY"`, `retry_count=2`, `attempts=3`, zero duplicate pages, line items, or chunks.
- **Status**: **PASS**

### 11. READY-Only Retrieval Lifecycle
- **Input**: `ready_invoice.pdf` (`READY`) and `processing_invoice.pdf` (`PROCESSING`, containing `"Stealth Corp supplied titanium"`).
- **Steps**: Query `"Who supplied titanium for Stealth Corp?"` while `PROCESSING` -> transition document to `READY` + increment `index_version` -> repeat exact same query.
- **Expected**: `"Not found in the indexed documents."` while `PROCESSING`; returns `"Stealth Corp"` (`cache_status=MISS`) once `READY`.
- **Observed**: Exact `"Not found in the indexed documents."` while `PROCESSING`; returned `"Stealth Corp"` with `cache_status="MISS"` after becoming `READY`.
- **Status**: **PASS**

### 12. Repeat-Query Cache Reuse
- **Input**: Repeated Meridian-scoped query `"Who supplied steel to Meridian Venue Works?"` over Meridian's `01_steel_distributor_invoice.pdf`.
- **Steps**: Send identical `POST /api/clients/{meridian_id}/chat` twice.
- **Expected**: First request `MISS`, second identical request `HIT` with identical grounded answer (`Rivetlane Metals Distribution`).
- **Observed**: `first="MISS"`, `repeat="HIT"`.
- **Status**: **PASS**

### 13. Cache Invalidation & Filter Isolation
- **Input**: New `READY` document (`02_Meridian_Venue_Works/02_credit_note_with_original_reference.pdf`) added to Meridian after cached query, plus `document_id` filter A vs filter B.
- **Steps**: Index new document -> repeat `"Who supplied steel to Meridian Venue Works?"`; also run same query with two different `document_id` filters.
- **Expected**: `index_version` increments and triggers `MISS` (no stale hits); different `document_id` filters do not collide.
- **Observed**: `index_version_before=2`, `index_version_after=3`, `after_new_ready_doc="MISS"`; filtered queries returned `MISS` and distinct document answers.
- **Status**: **PASS**

### 14. Same-Firm Unassigned Workspace Access Denial
- **Input**: `bob.a@practicedesk.example` (Firm A `ACCOUNTANT`, assigned to Meridian only).
- **Steps**: Attempt direct URL requests to Juniper workspace, documents list, document metadata, `/status`, `/extraction`, `/file`, `/pages/1/image`, `/export`, `/retry`, `/chat/sessions`, `/chat`.
- **Expected**: Every request returns `403 Forbidden`.
- **Observed**: All 11 endpoints returned `403`; Meridian returned `200`.
- **Status**: **PASS**

### 15. Cross-Firm Unauthorized Access Denial
- **Input**: `owner.b@practicedesk.example` (Firm B `OWNER`) + unauthenticated / invalid JWT checks.
- **Steps**: Attempt direct URL access to Firm A workspaces, document metadata, `/status`, `/extraction`, `/file`, `/pages/1/image`, `/export`, `/retry`, `/chat`.
- **Expected**: `403 Forbidden` for Firm B user; `401 Unauthorized` for missing/tampered JWT.
- **Observed**: All Firm A requests by Firm B returned `403`; missing/invalid JWT returned `401`; Firm B's own Harbor workspace returned `200`.
- **Status**: **PASS**

### 16. Client-Scoped Chat Isolation
- **Input**: Juniper conversation with `owner.a` asking about `"Alpha Timber"`, then switching to Meridian.
- **Steps**: Ask question in Juniper (`session_id` J1) -> attempt `POST /clients/{meridian}/chat` with `session_id=J1` -> attempt `GET /clients/{meridian}/chat/sessions/{J1}` -> list Meridian sessions -> ask same question in fresh Meridian chat.
- **Expected**: Cross-workspace session reuse returns `403`; Meridian session list excludes J1; fresh Meridian query returns `"Not found in the indexed documents."`.
- **Observed**: Cross-workspace `POST` & `GET` returned `403`; Meridian session list excluded J1; Meridian query returned `"Not found in the indexed documents."` (`cache_status="MISS"`).
- **Status**: **PASS**

---

## Honest Limitations & Next Improvements
1. **Rotated Single-Page JPG Table Parsing**: On `04_OCR_And_Recovery/timber_invoice_handwritten_rotated.jpg` (rotated 90°), orientation detection successfully selected `270°` upright rotation (`conf=0.984`), though JPEG recompression + RapidOCR column alignment on that single-page rotated crop still missed full structured table reconstruction compared to the crisp `02_timber_handwritten_scan.pdf` (`24/24` rows) and `timber_invoice_handwritten_page.png` (`16/16` rows).
2. **OCR Character Merging on Tight Tracking**: RapidOCR occasionally omits spaces inside descriptions (e.g., `Kiln-driedpineboard/lot07`) while preserving SKU, HSN, quantity, unit price, and taxable amount accurately.
3. **Production-Stack Execution Pending External Environment**: Docker Compose (`pgvector`, Redis, Celery, Tesseract), `sentence-transformers/all-MiniLM-L6-v2`, S3 object storage, and live Gemini API were not executed locally because Docker/Postgres/Redis/Tesseract and cloud credentials are not present on this machine.
