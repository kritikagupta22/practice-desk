# Practice Desk

**Practice Desk** is a multi-tenant, self-serve SaaS platform for accounting practices to ingest client accounting and legal documents, run selective OCR and structure-preserving extraction asynchronously, inspect provenance and warnings, export normalized JSON, and ask evidence-backed natural-language questions scoped strictly to each firm and client workspace.

---

## Reviewer Quick Start

### Live Demo
`<ADD AFTER DEPLOYMENT>`

### Repository
Public repository: `<ADD GITHUB REPO URL>`

### Demo Credentials (Synthetic Accounts Only)
Click **Initialize / Verify Demo Firms** on `/login` (enabled in dev, or in production only when `ENABLE_DEMO_SEED=true`). Password for all synthetic accounts: `DemoPass123!`

| Firm | Email | Role & Scope |
|---|---|---|
| Apex Ledger LLP (Firm A) | `owner.a@practicedesk.example` | `OWNER` (Juniper, Meridian, Cedar) |
| Apex Ledger LLP (Firm A) | `alice.a@practicedesk.example` | `ACCOUNTANT` (Juniper & Cedar only) |
| Apex Ledger LLP (Firm A) | `bob.a@practicedesk.example` | `ACCOUNTANT` (Meridian only — `403` on Juniper/Cedar) |
| Apex Ledger LLP (Firm A) | `client.juniper@practicedesk.example` | `CLIENT_USER` (Juniper Transit only) |
| Summit Tax Associates (Firm B) | `owner.b@practicedesk.example` | `OWNER` (Harbor Retail Group — `403` on Firm A) |

### Local Quick Start (Docker Compose)
```bash
cd practice-desk
cp .env.example .env
docker compose up --build
```
- Frontend: `http://localhost:5173`
- API & OpenAPI Docs: `http://localhost:8000/docs`
- Health / Readiness: `http://localhost:8000/health` and `http://localhost:8000/ready`

### Key Demo Flow
1. Log in as `owner.a@practicedesk.example`, open **Juniper Transit**, upload `01_steel_tax_invoice.pdf` and `02_timber_handwritten_scan.pdf`.
2. Inspect extracted tables/warnings/provenance and export JSON; ask `"Who supplied our steel stock, timber and safety shoes?"` and open cited evidence.
3. Switch to **Meridian Venue Works** (confirm Juniper chat context is isolated), inspect the 173-row register, and ask `"Who supplied our steel, who manufactured it, and what GSTIN belongs to the manufacturer?"`.
4. Open **Cedar Fulfilment**, ask about the delayed temperature-controlled shipment deadline (retrieves Page 13 `14 calendar days` clause vs notice), and verify an unsupported question returns `"Not found in the indexed documents."`.
5. Test repeat-query cache (`MISS -> HIT`), new-document `index_version` invalidation (`MISS`), duplicate upload dedup, damaged PDF failure isolation, and `403` denial as `bob.a` / `owner.b`.

---

## Architecture Summary

Practice Desk enforces two-level tenant isolation (`firm_id` and `client_workspace_id`) across API routes, database records, object storage keys, Redis cache keys, chat sessions, citations, and file downloads.

```text
React + Vite + Tailwind SPA
        │ (HTTPS + Bearer JWT)
        ▼
FastAPI API Tier (2-Level RBAC: firm_id + client_workspace_id)
  ├──► Object Storage (Local disk dev / S3-compatible prod)
  ├──► PostgreSQL + pgvector (SQLite parity fallback for local dev)
  ├──► Redis (Retrieval cache + Celery broker/result backend)
  └──► Celery Workers (Extraction -> Selective OCR -> Chunking -> Embeddings)
```

For full architecture and capacity design, see [HLD/README.md](HLD/README.md) and [LLD/README.md](LLD/README.md).

---

## Technology Stack

- **Frontend**: React 18, Vite, Tailwind CSS, React Router, Lucide Icons
- **Backend**: Python 3.12, FastAPI, SQLAlchemy 2.0, Pydantic v2, Alembic
- **Database & Vector Retrieval**: PostgreSQL 16 + `pgvector` (384-dim embeddings; SQLite fallback supported for local prototyping)
- **Authentication**: Argon2id password hashing (`argon2-cffi`), JWT (`PyJWT`), server-side RBAC (`OWNER`, `ADMIN`, `ACCOUNTANT`, `CLIENT_USER`)
- **Background Processing & Cache**: Celery + Redis (with documented in-process thread-pool + LRU/TTL fallback for single-node local dev)
- **Document Parsing & OCR**: PyMuPDF (`fitz`), `pdfplumber`, Pillow, Tesseract OCR (`pytesseract`) with RapidOCR ONNX (`rapidocr-onnxruntime`) fallback
- **Embeddings & LLM**: `sentence-transformers/all-MiniLM-L6-v2` (local 384-d) + configurable LLM provider (`gemini`, `openai_compatible`, or grounded `extractive_fallback`)
- **Storage**: `StorageBackend` abstraction (`LocalStorageBackend` for dev, `S3StorageBackend` via `boto3` for production)

---

## Feature List

- Self-serve signup for multi-user firms and solo one-person practices
- Firm creation, member management, client workspace creation, and workspace-level assignments (`OWNER`, `ADMIN`, `ACCOUNTANT`, `CLIENT_USER`)
- Batch document upload with magic-byte MIME validation and configurable limits
- Content-based workspace-scoped deduplication (`client_workspace_id + sha256`)
- Asynchronous background pipeline (`QUEUED` -> `EXTRACTING` -> `INDEXING` -> `READY` / `FAILED_EXTRACTION` / `FAILED_INDEXING`)
- Page-by-page transcription with selective OCR and automatic rotation correction
- Table extraction preserving header-cell relationships (tested on 173-row registers)
- Invoice & credit note extraction keeping `null` distinct from `0`, separate line-sum reconciliation, and mismatch warnings without silent mutation
- Entity role separation (`bill-to`, `seller/supplier`, `distributor`, `manufacturer`, `GST registrant`)
- Structure-aware chunking + hybrid vector & lexical retrieval over `READY` documents only
- Grounded Q&A with clickable page-level citations, honest `"Not found in the indexed documents."` behavior, and conflict comparison
- Redis retrieval cache with `index_version` automatic invalidation on new `READY` documents
- Interactive Evidence & Extraction Inspector with original document/page preview and JSON export

---

## Supported File Types & Input Limits

| Setting | Default | Description |
|---|---|---|
| Supported MIME types | `application/pdf`, `image/png`, `image/jpeg` | Verified via both extension and magic bytes |
| `MAX_UPLOAD_FILE_SIZE_BYTES` | `26214400` (25 MB) | Max bytes per uploaded file |
| `MAX_BATCH_FILES` | `20` | Max files per batch upload request |
| `MAX_DOCUMENTS_PER_WORKSPACE` | `50` | Max distinct documents per client workspace |
| `MAX_PDF_PAGES` | `100` | Max pages per PDF |
| `PER_FIRM_CONCURRENT_JOBS` | `3` | Noisy-neighbor fairness cap per firm |
| `JOB_MAX_RETRIES` | `3` | Finite exponential-backoff retries |

---

## Extraction, OCR & RAG Strategy

- **Selective OCR**: Each PDF page is inspected with `PyMuPDF` first. Pages with sufficient embedded selectable text (`>= 80` normalized chars) skip OCR (`ocr_invoked=false`) and extract tables with `pdfplumber`. Image uploads and sparse/scanned PDF pages are rendered at 200 DPI, contrast-enhanced with Pillow, orientation-checked (0°/90°/270°/180°), and processed via Tesseract (or RapidOCR when Tesseract binary is absent). Uncertain/handwritten low-confidence regions produce `ExtractionWarning` entries rather than fabricated text.
- **Hybrid RAG**: Structure-aware chunks preserve section headings, clause titles, and table headers. Queries combine 384-d cosine similarity with BM25-style IDF lexical + identifier matching (GSTINs, invoice numbers, clause numbers) strictly filtered by `firm_id`, `client_workspace_id`, and `Document.status == READY`.
- **Caching**: Retrieval results are cached under keys incorporating `firm_id`, `workspace_id`, `document_id`, `index_version`, `retrieval_model_version`, and normalized query hash. Becoming `READY` increments `workspace.index_version`, immediately invalidating prior cached queries.

---

## Setup & Running Locally

### Option A: Docker Compose (Recommended Full Stack: Postgres + pgvector + Redis + Celery + API + Frontend)

```bash
cd practice-desk
cp .env.example .env
docker compose up --build
```
- Frontend UI: `http://localhost:5173`
- Backend API & OpenAPI docs: `http://localhost:8000/docs`

### Option B: Local Development (Python + Node)

1. **Environment variables**:
   ```bash
   cp .env.example backend/.env
   ```
   Key variables (see [.env.example](.env.example)):
   - `DATABASE_URL` (`sqlite:///./practice_desk.db` for quick local dev, or `postgresql+psycopg://...` for Postgres+pgvector)
   - `REDIS_URL`, `CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND`
   - `USE_IN_PROCESS_WORKER` (`false` when running Celery worker, `true` for single-process local dev)
   - `STORAGE_BACKEND` (`local` or `s3`)
   - `LLM_PROVIDER` (`extractive_fallback`, `gemini`, or `openai_compatible`) and `GEMINI_API_KEY` / `OPENAI_API_KEY` (kept server-side only)

2. **Backend setup & migrations**:
   ```bash
   cd practice-desk/backend
   python -m venv .venv
   # Windows: .venv\Scripts\activate  | Linux/macOS: source .venv/bin/activate
   # Lightweight install (no PyTorch; uses EMBEDDING_BACKEND=hash + RapidOCR, suitable for <=512 MB RAM):
   pip install -r requirements-lite.txt
   # Full ML install (includes sentence-transformers / PyTorch for EMBEDDING_BACKEND=sentence_transformers):
   # pip install -r requirements-ml.txt   (or: pip install -r requirements.txt)
   alembic upgrade head
   uvicorn app.main:app --reload --port 8000
   ```

3. **Worker startup (when `USE_IN_PROCESS_WORKER=false`)**:
   ```bash
   cd practice-desk/backend
   celery -A app.worker.celery_app:celery_app worker --loglevel=info --concurrency=4
   ```

4. **Frontend startup**:
   ```bash
   cd practice-desk/frontend
   npm install
   npm run dev
   ```
   Open `http://localhost:5173`.

---

## Safe Seeded Demo Credentials (Development Only)

Click **Initialize / Verify Demo Firms** on `/login` (or `POST /api/system/seed-demo`, or `python -m app.services.seed`) to create two independent firms:

| Firm | User Email | Password | Role / Scope |
|---|---|---|---|
| Apex Ledger LLP (Firm A) | `owner.a@practicedesk.example` | `DemoPass123!` | `OWNER` (Juniper, Meridian, Cedar) |
| Apex Ledger LLP (Firm A) | `alice.a@practicedesk.example` | `DemoPass123!` | `ACCOUNTANT` (Juniper & Cedar only) |
| Apex Ledger LLP (Firm A) | `bob.a@practicedesk.example` | `DemoPass123!` | `ACCOUNTANT` (Meridian only — denied on Juniper/Cedar) |
| Apex Ledger LLP (Firm A) | `client.juniper@practicedesk.example` | `DemoPass123!` | `CLIENT_USER` (Juniper Transit only) |
| Summit Tax Associates (Firm B) | `owner.b@practicedesk.example` | `DemoPass123!` | `OWNER` (Harbor Retail Group — denied on Firm A) |

### Ingesting the Official Fixtures
```bash
python practice-desk/fixtures/ingest_demo_fixtures.py
```

---

## Running Automated Tests

```bash
cd practice-desk/backend
.venv\Scripts\python.exe -m pytest ../tests -v
```
For frontend production build check:
```bash
cd practice-desk/frontend
npm run build
```

---

## Cloud Deployment Guide

> `render.yaml` defines the Render API web service (`practice-desk-api`) and Celery worker (`practice-desk-worker`). You must manually provision the external PostgreSQL (`pgvector`), Redis, and S3-compatible storage services before deploying.

### 1. Database (Neon or Supabase PostgreSQL + `pgvector`)
- Create a PostgreSQL 16 database and enable `CREATE EXTENSION IF NOT EXISTS vector;` (also run automatically on Alembic upgrade / startup).
- Copy the SQLAlchemy driver URI: `postgresql+psycopg://<user>:<password>@<host>/<db>?sslmode=require` -> set as `DATABASE_URL` on **both** `practice-desk-api` and `practice-desk-worker`.

### 2. Redis (Upstash)
- Create a Redis instance on Upstash (copy the `rediss://default:<token>@<host>:6379` URI).
- Set `REDIS_URL`, `CELERY_BROKER_URL`, and `CELERY_RESULT_BACKEND` on **both** `practice-desk-api` and `practice-desk-worker` (Celery automatically configures TLS for `rediss://` URLs).

### 3. Object Storage (Cloudflare R2 or AWS S3)
- Create a **private** bucket (do NOT enable public bucket access; all downloads go through authorized `/api/documents/{id}/file`).
- Set on **both** `practice-desk-api` and `practice-desk-worker`:
  - `STORAGE_BACKEND=s3`
  - `S3_BUCKET=<bucket-name>`
  - `S3_REGION=auto` (for R2) or `us-east-1` (for S3)
  - `S3_ENDPOINT_URL=https://<account_id>.r2.cloudflarestorage.com` (leave empty for AWS S3)
  - `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`

### 4. Backend API & Worker (Render via `render.yaml` or Railway)

Choose the deployment profile that matches your plan's memory:

#### Profile A: Free Deployed Prototype (Render Free 512 MB RAM — Default in `render.yaml`)
Due to the 512 MB RAM limit on free-tier web containers, PyTorch + `sentence-transformers` cannot fit in memory alongside FastAPI, PDF rendering, and RapidOCR. `backend/Dockerfile` defaults to `INSTALL_ML_DEPS=false` (`requirements-lite.txt`):
- **Embeddings**: `EMBEDDING_BACKEND=hash` (deterministic 384-d hashing; zero PyTorch/torch import, preserves `pgvector Vector(384)` schema)
- **Worker**: `USE_IN_PROCESS_WORKER=true` with `IN_PROCESS_WORKER_CONCURRENCY=1` (processes one job at a time inside the web service)
- **OCR**: `OCR_ENGINE=rapidocr` (loaded lazily only when scanned/image pages require OCR)
- **Database / Cache / LLM**: Neon `pgvector` + Upstash Redis cache + server-side Gemini API
- **Security**: Generate/provide a `SECRET_KEY` of **at least 32 bytes** (enforced at startup when `APP_ENV=production`)
- Set `APP_ENV=production`, `ENABLE_DEMO_SEED=true` (only for public reviewer demos), `CORS_ORIGINS=https://<your-vercel-domain>.vercel.app`, `LLM_PROVIDER=gemini`, `GEMINI_API_KEY=<key>`, `RETRIEVAL_MODEL_VERSION=hybrid-hash-v1`.

#### Profile B: Full Production Architecture (`>= 2 GB` RAM + Dedicated Worker)
- Rebuild image with `--build-arg INSTALL_ML_DEPS=true` (`requirements-ml.txt`).
- Uncomment/provision `practice-desk-worker` running `celery -A app.worker.celery_app:celery_app worker --loglevel=info --concurrency=2`.
- Set `USE_IN_PROCESS_WORKER=false`, `EMBEDDING_BACKEND=sentence_transformers`, `EMBEDDING_MODEL_NAME=all-MiniLM-L6-v2`, `RETRIEVAL_MODEL_VERSION=hybrid-minilm-v1`, and `STORAGE_BACKEND=s3`.

> Both profiles run `alembic upgrade head` via `practice-desk-api` container startup (or deploy command) and expose lightweight `/health` and `/ready` endpoints (neither imports OCR, embeddings, or LLMs).

### 5. Frontend (Vercel)
- Import repository in Vercel with **Root Directory** set to `frontend` (or `practice-desk/frontend`).
- `frontend/vercel.json` configures `npm run build`, output directory `dist`, and SPA rewrites (`/(.*) -> /index.html`) so refreshing routes like `/clients/:id/chat` works without 404.
- Set Vercel environment variable: `VITE_API_BASE_URL=https://<your-render-api-url>.onrender.com/api`.
- After Vercel deploys, copy its domain into `CORS_ORIGINS` on Render and redeploy/restart the API service.

---

## External APIs / Tools / Models Disclosure

- **Embeddings**: Configurable via `EMBEDDING_BACKEND`:
  - `hash`: Deterministic 384-d feature hashing (zero PyTorch/ML RAM; used in the 512 MB free-tier prototype).
  - `sentence_transformers`: `all-MiniLM-L6-v2` (local 384-d semantic transformer; used in full-RAM Docker/production deployments).
- **OCR**: Tesseract OCR (`pytesseract`) when system binary is installed (`OCR_ENGINE=auto|tesseract`); `rapidocr-onnxruntime` (local ONNX PaddleOCR, lazily initialized) when configured or when Tesseract binary is unavailable.
- **LLM**: Optional remote server-side Google Gemini API (`GEMINI_API_KEY`) or OpenAI-compatible API; defaults to grounded `extractive_fallback` when no external key is configured. No local generative model is loaded.

## Known Limitations

- Handwritten OCR accuracy on cursive/noisy scans is inherently bounded; uncertain regions are surfaced as warnings rather than guessed.
- Without a live external LLM key, `extractive_fallback` formats grounded multi-document bullet syntheses rather than fluent prose paraphrasing.
- Local SQLite dev mode runs vector cosine similarity in Python memory over workspace chunks rather than PostgreSQL `pgvector` HNSW indexes.
