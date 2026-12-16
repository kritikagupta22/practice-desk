# API Contracts

All business endpoints are mounted under `/api` (OpenAPI interactive docs at `/docs`). Protected endpoints require `Authorization: Bearer <jwt>`.

## 0. Health & Demo Seed
- `GET /health` & `GET /api/health` -> `200 OK`: Lightweight liveness check returning `{"status": "ok"}` (no secrets or internal config).
- `GET /ready` & `GET /api/ready` -> `200 OK` / `503 Service Unavailable`: Database connectivity check (`SELECT 1`).
- `POST /api/system/seed-demo` -> `200 OK` (dev, or `ENABLE_DEMO_SEED=true`) / `403 Forbidden` (prod default): Idempotently creates synthetic `@practicedesk.example` demo firms/workspaces without overwriting existing users.

## 1. Authentication
- `POST /api/auth/signup` -> `201 Created`: Creates user and optional firm/solo practice (`OWNER`), returns `{ access_token, token_type, user, firms }`.
- `POST /api/auth/login` -> `200 OK`: Verifies Argon2id hash, returns `{ access_token, token_type, user, firms }`.
- `GET /api/auth/me` -> `200 OK`: Returns `{ user, firms }`.

## 2. Firms & Members
- `GET /api/firms` -> `200 OK`: Firms where caller holds membership.
- `POST /api/firms` -> `201 Created`: Creates additional firm tenant with caller as `OWNER`.
- `GET /api/firms/{firm_id}/members` -> `200 OK`: Firm roster (requires firm membership).
- `POST /api/firms/{firm_id}/members` -> `201 Created`: Adds/invites firm member (requires `OWNER` or `ADMIN`).

## 3. Client Workspaces & Assignments
- `GET /api/clients?firm_id=...` -> `200 OK`: Lists workspaces visible to user (`OWNER`/`ADMIN`: all in firm; `ACCOUNTANT`/`CLIENT_USER`: assigned only).
- `POST /api/clients` -> `201 Created`: Creates workspace (`OWNER`/`ADMIN` only).
- `GET /api/clients/{id}` -> `200 OK`: Returns workspace metadata (`403` if unauthorized).
- `POST /api/clients/{id}/members` -> `201 Created`: Assigns `ACCOUNTANT` or `CLIENT_USER` to workspace (`OWNER`/`ADMIN` only).
- `DELETE /api/clients/{id}/members/{user_id}` -> `204 No Content`.

## 4. Documents, Extraction & Export
- `POST /api/clients/{id}/documents` -> `202 Accepted`: Multipart batch upload (`files`), optional `simulate_transient_failures`, `simulate_stage`. Validates MIME magic bytes, size, batch size, workspace document cap, SHA-256 deduplication; enqueues background job and returns immediately.
- `GET /api/clients/{id}/documents` -> `200 OK`: Lists workspace documents.
- `GET /api/documents/{id}` -> `200 OK` (`403` if cross-firm or unassigned workspace).
- `GET /api/documents/{id}/status` -> `200 OK`: Returns document status + full `jobs` attempt history.
- `GET /api/documents/{id}/extraction` -> `200 OK`: Returns `{ document, pages, warnings, invoices, structured_data }`.
- `GET /api/documents/{id}/export` -> `200 OK`: Downloadable JSON matching `schema_version: "practice-desk.extraction.v1"`:
  ```json
  {
    "schema_version": "practice-desk.extraction.v1",
    "document": { "id": "...", "firm_id": "...", "client_workspace_id": "...", "status": "READY", "sha256": "..." },
    "warnings": [ { "page_number": 2, "warning_type": "invoice_total_mismatch", "message": "...", "source_text": "..." } ],
    "invoices": [ { "vendor_name": "...", "manufacturer_name": null, "displayed_total": 112406.8, "calculated_line_total": 95260.0, "line_items": [...] } ],
    "structured_data": { "document_type": "...", "tables": [...] },
    "pages": [ { "page_number": 1, "extraction_method": "embedded_text", "ocr_invoked": false, "normalized_text": "...", "tables": [...] } ]
  }
  ```
- `GET /api/documents/{id}/file` -> `200 OK`: Streams original PDF/PNG/JPEG bytes (protected by `require_workspace_access`).
- `GET /api/documents/{id}/pages/{page_number}/image` -> `200 OK`: Renders PDF page PNG at 150 DPI or returns image bytes.
- `POST /api/documents/{id}/retry` -> `202 Accepted`: Enqueues an idempotent retry job.

## 5. Client-Scoped Chat & RAG
- `GET /api/clients/{id}/chat/sessions` -> `200 OK`
- `POST /api/clients/{id}/chat/sessions` -> `201 Created`
- `GET /api/clients/{id}/chat/sessions/{session_id}` -> `200 OK` (`403` if session belongs to another workspace/firm/user)
- `POST /api/clients/{id}/chat` -> `200 OK`: Returns `{ session_id, index_version, cache_status ("HIT"|"MISS"), cache_backend, provider_used, grounded, user_message, assistant_message }` with `citations[]`.
