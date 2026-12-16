# Practice Desk — Requirements Checklist

Legend:
- `[x]` Implemented AND actually verified in this environment
- `[~]` Implemented in code/config, not executed against live external/production service in this environment
- `[ ]` Incomplete

| Section | Requirement | Status | Implementation / Verification Location |
|---|---|---|---|
| 1 | Self-serve signup, firm creation, solo accountant practice, member & workspace management | `[x]` | `backend/app/api/routes_auth.py`, `routes_firms.py`, `routes_clients.py`; `tests/test_security_and_tenancy.py` |
| 2 | Two-level multi-tenancy (`firm_id` + `client_workspace_id`), 4 roles (`OWNER`, `ADMIN`, `ACCOUNTANT`, `CLIENT_USER`), direct URL denial | `[x]` | `backend/app/core/deps.py`, `models/auth.py`; verified 403 cross-firm & unassigned same-firm across 11 endpoints in `tests/test_security_and_tenancy.py` |
| 3 | Recommended stack: React+Vite+Tailwind, FastAPI+SQLAlchemy+Pydantic, Postgres+pgvector, Redis+Celery, PyMuPDF+pdfplumber, OCR, S3/local | `[~]` | Implemented across `backend/`, `frontend/`, `docker-compose.yml`, `alembic/`; verified locally on SQLite parity, in-process async worker, RapidOCR & `vite build`; live Postgres+pgvector, Redis+Celery & Tesseract containers pending Docker/cloud runtime |
| 4 | Supported inputs (PDF/PNG/JPEG), batching, 50-doc workspace limit, MIME magic-byte & size validation | `[x]` | `backend/app/api/routes_documents.py`; `tests/test_upload_dedup_and_retries.py` |
| 5 | Page-by-page transcription, selective OCR (skip clean PDFs), deskew & orientation correction, uncertainty warnings | `[x]` | `backend/app/services/extraction.py`; verified on clean PDFs, scans, mixed packet & rotated JPG in `tests/test_evaluation_12_checks.py` |
| 6 | Preserve reading order, headings, tables with header-cell mapping (173-row GST register) | `[x]` | `backend/app/services/extraction.py`, `chunking.py`; verified 173 rows across 7 pages + RAG search in `tests/test_fixtures_extraction_and_rag.py` |
| 7 | Invoice/credit note extraction, `null` vs `0`, independent line-sum check & mismatch warnings | `[x]` | `backend/app/services/extraction.py`; verified 24/24 timber rows (`232036.0` vs `273877.48`), 3/3 scanned PNG rows (`3240.0` vs `3250.0`), and `null` vs `0.0` in `tests/test_evaluation_12_checks.py` |
| 8 | Traceable provenance (`document_id`, `page_number`, `bbox`/`source_text`), inspector UI, JSON export | `[x]` | `routes_documents.py` (`/extraction`, `/export`), `frontend/src/pages/DocumentInspectorPage.jsx` |
| 9 | Async background processing (`QUEUED`/`PROCESSING`/`READY`/`FAILED` + internal stages), `READY`-only search | `[x]` | `worker/tasks.py`, `services/pipeline.py`; verified `PROCESSING` exclusion & post-`READY` discovery in `tests/test_upload_dedup_and_retries.py` |
| 10 | SHA-256 content-based workspace deduplication (`client_workspace_id + sha256`), same name + diff bytes = new doc, cross-workspace isolation | `[x]` | `routes_documents.py`, `models/documents.py`; `tests/test_upload_dedup_and_retries.py` |
| 11 | Idempotent retries, finite exponential backoff, transient failure recovery | `[x]` | `services/pipeline.py`; DB-level zero-duplicate verification in `tests/test_upload_dedup_and_retries.py` |
| 12 | Workspace-scoped hybrid RAG, clause-aware chunking, buried clause in 24-page agreement | `[x]` | `services/chunking.py`, `services/retrieval.py`; `tests/test_fixtures_extraction_and_rag.py` |
| 13 | Evidence-backed answers with navigable citations & `[Open evidence]` | `[x]` | `services/llm.py`, `frontend/src/pages/ChatPage.jsx`, `DocumentInspectorPage.jsx` |
| 14 | Honest no-answer behavior (`Not found in the indexed documents.`) | `[x]` | `services/llm.py` (`_has_sufficient_evidence`); `tests/test_evaluation_12_checks.py` |
| 15 | Accounting entity role separation (supplier vs manufacturer vs bill-to, separate GSTIN citations) | `[x]` | `services/extraction.py`, `services/llm.py`; Meridian test in `tests/test_fixtures_extraction_and_rag.py` |
| 16 | Conflicting/modifying documents comparison (service notice vs agreement) | `[x]` | `services/llm.py`; Cedar test in `tests/test_fixtures_extraction_and_rag.py` |
| 17 & 18 | Required demo questions (Juniper, Meridian, Cedar 24-page buried clause + no-answer) without hard-coding | `[x]` | `tests/test_fixtures_extraction_and_rag.py` |
| 19 | Query cache reuse (`HIT`/`MISS`), `index_version` invalidation on new `READY` doc, filter isolation | `[x]` | `backend/app/core/cache.py`, `services/retrieval.py`, `services/pipeline.py`; `tests/test_evaluation_12_checks.py`, `test_upload_dedup_and_retries.py` |
| 20 | Client-scoped chat context enforced server-side & UI | `[x]` | `routes_chat.py`, `frontend/src/pages/ChatPage.jsx`; `tests/test_security_and_tenancy.py` |
| 21 & 22 | Clean SaaS UI + File/Evidence Viewer covering all required routes | `[x]` | `frontend/src/pages/*`, `vite build` succeeded |
| 23 & 24 | Normalized 15-table data model + Alembic migrations + Argon2id/JWT/security/prompt-injection guard | `[x]` | `backend/app/models/*`, `backend/alembic/versions/0001_initial_schema.py`, `core/security.py` |
| 25 | Documented REST API + OpenAPI | `[x]` | `LLD/api-contracts.md`, FastAPI `/docs` |
| 26–30 | Top-level `HLD/` & `LLD/` with Mermaid diagrams, fairness, dependency failure, cost trade-offs | `[x]` | `HLD/*`, `LLD/*` |
| 31 & 32 | Automated tests & `evaluation/evaluation.md` with 16 real observed checks | `[x]` | `tests/*`, `evaluation/evaluation.md` |
| 35 & 36 | `README.md` & deployment configs (`docker-compose.yml`, `render.yaml`, `vercel.json`, `.env.example`) | `[~]` | Written and statically audited; live public deployment requires GitHub push + cloud accounts (Render, Vercel, Neon/Supabase, Upstash, S3/R2) |
