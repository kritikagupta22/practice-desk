# Practice Desk

**Practice Desk** is a multi-tenant, self-serve SaaS platform for accounting practices to ingest client accounting and legal documents, run selective OCR and structure-preserving extraction asynchronously, inspect provenance and warnings, export normalized JSON, and ask evidence-backed natural-language questions scoped strictly to each firm and client workspace.

---

## Reviewer Quick Start

### Live Demo

https://practice-desk-six.vercel.app

### Public Repository

https://github.com/kritikagupta22/practice-desk

### Demo Credentials

Click **Initialize / Verify Demo Firms** on `/login` if the demo firms have not already been initialized.

Demo seeding is enabled in development and can be enabled in the reviewer deployment with:

```text
ENABLE_DEMO_SEED=true
```

Password for all synthetic demo accounts:

```text
DemoPass123!
```

| Firm | Email | Role & Scope |
|---|---|---|
| Apex Ledger LLP (Firm A) | `owner.a@practicedesk.example` | `OWNER` — Juniper, Meridian, Cedar |
| Apex Ledger LLP (Firm A) | `alice.a@practicedesk.example` | `ACCOUNTANT` — Juniper & Cedar only |
| Apex Ledger LLP (Firm A) | `bob.a@practicedesk.example` | `ACCOUNTANT` — Meridian only; denied on Juniper/Cedar |
| Apex Ledger LLP (Firm A) | `client.juniper@practicedesk.example` | `CLIENT_USER` — Juniper Transit only |
| Summit Tax Associates (Firm B) | `owner.b@practicedesk.example` | `OWNER` — Harbor Retail Group; denied on Firm A |

### Recommended Reviewer Flow

1. Log in as `owner.a@practicedesk.example`.
2. Open **Juniper Transit** and upload the steel invoice and timber scan.
3. Inspect transcription, structured rows, warnings and provenance.
4. Ask:
   - `Who supplied our steel stock, timber and safety shoes?`
   - `What GSTIN is listed for the timber supplier?`
5. Switch to **Meridian Venue Works** and ask:
   - `Who supplied our steel, who manufactured it, and what GSTIN belongs to the manufacturer?`
6. Verify that supplier and manufacturer evidence are cited separately.
7. Open **Cedar Fulfilment** and ask:
   - `What is the claim deadline for a delayed temperature-controlled shipment? Does the service notice state a different deadline, or does the agreement supply it?`
8. Verify retrieval of the buried agreement clause rather than relying on the opening pages.
9. Ask an unsupported question and verify:
   - `Not found in the indexed documents.`
10. Test duplicate upload handling, damaged-file isolation, cache reuse and access-control boundaries.

> The public backend uses a free hosting tier and may require a short cold start after inactivity.

---

## Architecture Summary

Practice Desk enforces two-level tenant isolation using both:

- `firm_id`
- `client_workspace_id`

These boundaries are enforced server-side across:

- API routes
- documents
- extraction results
- object-storage keys
- search/retrieval
- chat sessions
- citations
- exports
- cache keys
- file downloads

### Production-Scale Target Architecture

```text
React + Vite + Tailwind SPA
        │
        │ HTTPS + Bearer JWT
        ▼
FastAPI API Tier
        │
        ├──► PostgreSQL + pgvector
        │
        ├──► Redis
        │
        ├──► Private S3-Compatible Object Storage
        │
        └──► Background Processing
                 │
                 ├── Extraction
                 ├── Selective OCR
                 ├── Structure-Aware Chunking
                 └── Embeddings
```

The full production design uses independently scalable Celery workers.

The free deployed prototype uses a bounded in-process worker because the hosting environment does not provide a dedicated free worker service.

For detailed architecture and capacity design:

- [HLD/README.md](HLD/README.md)
- [LLD/README.md](LLD/README.md)

---

## Technology Stack

- **Frontend:** React 18, Vite, Tailwind CSS, React Router, Lucide Icons
- **Backend:** Python 3.12, FastAPI, SQLAlchemy 2.0, Pydantic v2, Alembic
- **Production Database:** Neon PostgreSQL + `pgvector`
- **Local Database:** SQLite parity mode
- **Authentication:** Argon2id password hashing + JWT
- **Authorization:** server-side `OWNER`, `ADMIN`, `ACCOUNTANT`, `CLIENT_USER` RBAC
- **Cache / Queue:** Upstash Redis
- **Document Parsing:** PyMuPDF, pdfplumber, Pillow
- **OCR:** RapidOCR ONNX for the lightweight deployment; configurable Tesseract support
- **Embeddings:** configurable deterministic 384-dimensional hash embeddings or `all-MiniLM-L6-v2`
- **LLM:** Google Gemini with grounded extractive fallback
- **Object Storage:** S3-compatible `StorageBackend`
- **Public Demo Storage:** private Filebase S3-compatible bucket
- **Frontend Hosting:** Vercel
- **Backend Hosting:** Render

---

## Feature List

- Self-serve signup for firms and solo accounting practices
- Firm and workspace membership management
- Client workspace assignments
- Two-level server-side tenant isolation
- PDF, PNG and JPEG uploads
- Batch uploads
- Maximum 50 documents per workspace
- Magic-byte MIME validation
- SHA-256 workspace-scoped deduplication
- Asynchronous/background document processing
- Explicit processing states
- Selective OCR
- Page-by-page transcription
- Rotation handling
- Structure-preserving table extraction
- Invoice and credit-note extraction
- `null` preserved separately from explicit zero
- Invoice total reconciliation warnings
- Handwriting/ambiguity warnings
- Page/source provenance
- JSON extraction export
- Hybrid vector + lexical retrieval
- `READY`-only search
- Grounded natural-language Q&A
- Page-level evidence citations
- Honest no-answer behavior
- Conflict-aware evidence presentation
- Query cache with `index_version` invalidation
- Retry/idempotency handling
- Safe failure isolation
- Private persistent object storage
- Safe reviewer-demo reset

---

## Supported File Types & Input Limits

| Setting | Default | Description |
|---|---:|---|
| Supported MIME types | PDF, PNG, JPEG | Verified using extension and magic bytes |
| `MAX_UPLOAD_FILE_SIZE_BYTES` | `26214400` | 25 MB per file |
| `MAX_BATCH_FILES` | `20` | Maximum files per upload request |
| `MAX_DOCUMENTS_PER_WORKSPACE` | `50` | Maximum distinct documents per client |
| `MAX_PDF_PAGES` | `100` | Maximum PDF pages |
| `PER_FIRM_CONCURRENT_JOBS` | `3` | Production noisy-neighbor fairness cap |
| `JOB_MAX_RETRIES` | `3` | Finite retry limit |

Unsupported, oversized, corrupted or unreadable files are rejected or moved to a clearly identified failure state rather than guessed or silently ignored.

---

## Extraction & OCR Strategy

Practice Desk uses a selective extraction pipeline rather than OCRing every document.

### Selectable-Text Pages

Each PDF page is first inspected using PyMuPDF.

If sufficient embedded text is available:

```text
embedded text
    ↓
reading-order transcription
    ↓
pdfplumber/table extraction
```

OCR is not initialized for these pages.

This reduces processing time, memory consumption and OCR-induced errors.

### Scanned / Image Pages

The lightweight deployed profile uses:

```text
OCR_ENGINE=rapidocr
```

When RapidOCR is explicitly configured:

- Tesseract is not invoked
- no Tesseract subprocess is spawned
- OCR is initialized lazily
- pages are processed individually
- oversized images are bounded before OCR
- orientation probing uses a reduced-resolution image
- full-resolution OCR runs only on the selected orientation
- intermediate image buffers are released page-by-page

Current lightweight OCR configuration:

```text
OCR_ENGINE=rapidocr
OCR_RENDER_DPI=220
OCR_MAX_IMAGE_DIM=2600
OCR_ORIENTATION_PROBE_DIM=1000
```

`OCR_ENGINE=tesseract` remains available for environments where Tesseract is explicitly desired.

`OCR_ENGINE=auto` provides the documented automatic engine-selection behavior.

Uncertain or ambiguous regions are surfaced as warnings rather than guessed.

---

## Structured Extraction

For invoices and credit notes, extraction preserves:

- vendor/supplier
- invoice/document number
- date
- currency
- line-item description
- quantity
- unit price
- amount
- displayed total
- calculated line total

Missing values remain `null`.

An explicit zero remains `0`.

Displayed totals are never silently changed. If extracted rows do not reconcile with the printed total, Practice Desk records a warning and preserves both values.

Each extracted field/row is linked back to its source document and page.

---

## Retrieval & Grounded Q&A

Practice Desk performs retrieval only over:

```text
Document.status == READY
```

Search is always filtered by:

```text
firm_id
client_workspace_id
```

and optionally by a selected document.

### Hybrid Retrieval

The search path combines:

- 384-dimensional vector similarity
- lexical scoring
- identifier matching
- clause/section awareness

Identifier retrieval helps locate exact values such as:

- GSTINs
- invoice numbers
- document numbers
- clause numbers

PostgreSQL deployments use `pgvector` cosine-distance retrieval.

SQLite development mode computes vector similarity in Python.

### Entity Role Separation

The answer layer distinguishes:

- bill-to party
- seller
- supplier
- distributor
- manufacturer
- GST registrant

The system does not infer undocumented relationships.

### No-Answer Behavior

When the indexed evidence does not establish an answer:

```text
Not found in the indexed documents.
```

is returned instead of allowing unsupported model inference.

---

## Evidence & Citations

Answers can include:

- source document
- 1-based page number
- supporting passage
- surrounding section/clause context
- navigable evidence link

Original documents are stored privately and served only through authenticated/authorized backend routes.

The public demo uses persistent Filebase S3-compatible storage so uploaded originals survive backend restarts and redeployments.

---

## Retrieval Cache

Repeated retrieval work can be reused.

Cache keys incorporate:

```text
firm_id
workspace_id
document_id/filter
index_version
retrieval_model_version
normalized query hash
embedding backend/model signature
```

When a new document becomes `READY`, the workspace `index_version` increments.

This prevents stale evidence from being returned after the searchable corpus changes.

---

## Background Processing & Recovery

Document lifecycle:

```text
QUEUED
   ↓
PROCESSING / EXTRACTING
   ↓
PROCESSING / INDEXING
   ↓
READY
```

Failures are distinguished as:

```text
FAILED_EXTRACTION
FAILED_INDEXING
```

Processing stages are designed to be idempotent.

Retries use finite limits and do not intentionally duplicate:

- pages
- structured rows
- invoice items
- chunks
- embeddings

A failed document does not block unrelated jobs.

The deliberately corrupted fixture is expected to fail safely while healthy documents remain usable.

---

## Demo Reset

For reviewer-demo preparation, Practice Desk provides a controlled reset operation:

```http
POST /api/system/reset-demo
```

The reset operation is available only in the controlled demo environment and requires:

- authenticated user
- appropriate seeded demo `OWNER`/`ADMIN` access
- `ENABLE_DEMO_SEED=true` in production

The reset removes document-derived demo activity including:

- documents
- document jobs
- pages
- extraction records
- invoices and line items
- warnings
- chunks/embeddings
- chats/messages
- citations
- retrieval cache entries
- associated demo S3 objects

It preserves:

- firms
- users
- password hashes
- workspaces
- firm memberships
- workspace assignments
- RBAC configuration
- non-demo customer data

The reset operation is idempotent.

It is not intended to be a general-purpose production database-wipe endpoint.

---

## Setup & Running Locally

### Option A — Docker Compose

```bash
cd practice-desk
cp .env.example .env
docker compose up --build
```

Services:

```text
Frontend: http://localhost:5173
API:      http://localhost:8000
Docs:     http://localhost:8000/docs
Health:   http://localhost:8000/health
Ready:    http://localhost:8000/ready
```

---

### Option B — Local Development

Create environment configuration:

```bash
cp .env.example backend/.env
```

### Backend

```bash
cd practice-desk/backend

python -m venv .venv
```

Windows:

```text
.venv\Scripts\activate
```

Linux/macOS:

```bash
source .venv/bin/activate
```

For the lightweight installation:

```bash
pip install -r requirements-lite.txt
```

For the full ML installation:

```bash
pip install -r requirements-ml.txt
```

Run migrations:

```bash
alembic upgrade head
```

Start API:

```bash
uvicorn app.main:app --reload --port 8000
```

### Celery Worker

When:

```text
USE_IN_PROCESS_WORKER=false
```

run:

```bash
celery -A app.worker.celery_app:celery_app worker --loglevel=info --concurrency=4
```

### Frontend

```bash
cd practice-desk/frontend
npm install
npm run dev
```

---

## Important Environment Variables

See `.env.example` for the complete configuration contract.

### Core

```text
APP_ENV
SECRET_KEY
DATABASE_URL
CORS_ORIGINS
ENABLE_DEMO_SEED
```

### Redis / Background Processing

```text
REDIS_URL
CELERY_BROKER_URL
CELERY_RESULT_BACKEND
USE_IN_PROCESS_WORKER
IN_PROCESS_WORKER_CONCURRENCY
```

### OCR

```text
OCR_ENGINE
OCR_RENDER_DPI
OCR_MAX_IMAGE_DIM
OCR_ORIENTATION_PROBE_DIM
```

### Embeddings

```text
EMBEDDING_BACKEND
EMBEDDING_DIM
EMBEDDING_MODEL_NAME
RETRIEVAL_MODEL_VERSION
```

### Object Storage

```text
STORAGE_BACKEND
S3_BUCKET
S3_REGION
S3_ENDPOINT_URL
S3_ACCESS_KEY_ID
S3_SECRET_ACCESS_KEY
```

### LLM

```text
LLM_PROVIDER
GEMINI_MODEL
GEMINI_API_KEY
```

Never commit real credentials.

---

## Public Demo Deployment

### Frontend

Hosted on Vercel:

https://practice-desk-six.vercel.app

Frontend configuration:

```text
VITE_API_BASE_URL=https://practice-desk-api-r3ew.onrender.com/api
```

### Backend

Hosted on Render:

```text
https://practice-desk-api-r3ew.onrender.com
```

Health endpoints:

```text
/health
/ready
/api/health
/api/ready
```

### Database

The deployed prototype uses:

```text
Neon PostgreSQL
+
pgvector
```

The `vector` extension must be enabled:

```sql
CREATE EXTENSION IF NOT EXISTS vector;
```

### Redis

The deployed prototype uses Upstash Redis over TLS (`rediss://`) for:

- retrieval cache
- Celery-compatible broker/result configuration

### Object Storage

The public demo uses a private Filebase S3-compatible bucket.

Example configuration:

```text
STORAGE_BACKEND=s3
S3_BUCKET=<private-bucket-name>
S3_REGION=auto
S3_ENDPOINT_URL=https://s3.filebase.io
S3_ACCESS_KEY_ID=<secret>
S3_SECRET_ACCESS_KEY=<secret>
```

Do not expose or commit the actual access credentials.

---

## Deployment Profiles

### Profile A — Free Reviewer Prototype

Designed for a constrained Render free web service.

```text
EMBEDDING_BACKEND=hash
EMBEDDING_DIM=384
RETRIEVAL_MODEL_VERSION=hybrid-hash-v1

USE_IN_PROCESS_WORKER=true
IN_PROCESS_WORKER_CONCURRENCY=1

OCR_ENGINE=rapidocr

STORAGE_BACKEND=s3

LLM_PROVIDER=gemini
```

Characteristics:

- no PyTorch
- no sentence-transformers runtime
- deterministic 384-dimensional embeddings
- pgvector-compatible schema
- bounded background concurrency
- lazy OCR initialization
- persistent S3-compatible storage
- remote Gemini generation

A production `SECRET_KEY` must be at least 32 bytes.

### Profile B — Production-Scale Architecture

Recommended for higher-resource infrastructure:

```text
USE_IN_PROCESS_WORKER=false

EMBEDDING_BACKEND=sentence_transformers
EMBEDDING_MODEL_NAME=all-MiniLM-L6-v2
EMBEDDING_DIM=384
RETRIEVAL_MODEL_VERSION=hybrid-minilm-v1

STORAGE_BACKEND=s3
```

Production deployments should use:

- dedicated Celery workers
- independently scalable OCR/indexing workers
- durable S3-compatible storage
- PostgreSQL + pgvector
- Redis
- appropriate worker memory/CPU limits
- queue/backlog monitoring

---

## Running Automated Tests

From the project root:

```bash
backend/.venv/Scripts/python.exe -m pytest -v
```

or from `backend`:

```bash
.venv\Scripts\python.exe -m pytest ../tests -v
```

Frontend production build:

```bash
cd frontend
npm run build
```

The automated suite covers areas including:

- tenant isolation
- workspace authorization
- demo seed safety
- upload validation
- SHA-256 deduplication
- same-filename/different-byte handling
- damaged PDF isolation
- retry/idempotency
- READY-only retrieval
- cache reuse/invalidation
- pgvector query construction
- embedding backend isolation
- OCR engine selection
- manufacturer-registration OCR
- safe demo reset

---

## Official Fixture Demonstrations

The evaluation exercises include:

### Juniper Transit

- selectable-text steel invoice
- scanned/handwritten timber invoice
- structured line extraction
- reconciliation warnings
- supplier/GSTIN retrieval

### Meridian Venue Works

- distributor invoice
- credit note
- manufacturer registration scan
- 173-row GST register
- supplier/manufacturer role separation
- manufacturer GSTIN evidence

### Cedar Fulfilment

- service notice
- 24-page agreement
- mixed handwritten receiving log
- buried clause retrieval
- conflicting/related deadline evidence

### OCR & Recovery

- scanned invoice
- rotated image
- deliberately damaged PDF
- retry/failure isolation

---

## Security & Tenant Isolation

Every sensitive operation is authorized server-side.

The system verifies firm/workspace access for:

- workspace metadata
- documents
- document status
- extraction
- original files
- page images
- exports
- retry
- chat
- chat sessions
- retrieval
- citations

A user cannot gain access merely by modifying a workspace/document ID in the browser.

Missing or invalid authentication returns `401`.

Authenticated but unauthorized cross-firm or unassigned-workspace access returns `403`.

---

## High-Level Design

See:

```text
HLD/
```

The HLD documents:

- system architecture
- upload/processing/indexing/chat flow
- tenant boundaries
- scale assumptions
- backlog signals
- query latency monitoring
- worker scaling
- noisy-neighbor controls
- OCR/model dependency failure behavior
- storage/indexing/cost trade-offs

---

## Low-Level Design

See:

```text
LLD/
```

The LLD documents:

- API contracts
- authentication
- database schema
- access checks
- document-processing states
- retry behavior
- deduplication
- citation mapping
- retrieval
- upload-to-search sequence

---

## Evaluation

See:

```text
evaluation/evaluation.md
```

The evaluation records repeatable checks across:

- extraction
- OCR
- structured data
- long-document retrieval
- no-answer behavior
- duplicate handling
- recovery
- READY-only retrieval
- cache reuse
- cache invalidation
- tenant isolation
- workspace isolation

Each evaluation check records expected and observed behavior.

---

## External APIs / Tools / Models Disclosure

### Embeddings

Configurable through `EMBEDDING_BACKEND`.

**Free deployed prototype:**

```text
hash
```

Deterministic 384-dimensional feature hashing with no PyTorch dependency.

**Full ML deployment:**

```text
sentence_transformers
```

using:

```text
all-MiniLM-L6-v2
```

### OCR

Supported OCR modes:

```text
rapidocr
tesseract
auto
```

The public lightweight deployment explicitly uses:

```text
OCR_ENGINE=rapidocr
```

RapidOCR runs locally using ONNX and is lazily initialized.

Tesseract remains available as an explicitly configurable alternative.

### LLM

The deployed demo uses the Google Gemini API server-side.

The application also supports a grounded extractive fallback when an external LLM is unavailable.

No local generative model is loaded.

---

## Known Limitations

- OCR accuracy on cursive, noisy or severely degraded handwriting is inherently limited.
- Ambiguous text is surfaced for review rather than fabricated.
- The free deployed prototype is constrained by the hosting provider's CPU/RAM limits; background concurrency is intentionally restricted.
- The lightweight hash embedding backend is designed for the constrained reviewer deployment and is less semantically expressive than the full MiniLM profile.
- Local SQLite development computes vector similarity in Python rather than using PostgreSQL HNSW indexes.
- External services such as Gemini, Redis and object storage can introduce transient latency or availability failures; the application uses bounded failure/retry behavior rather than infinite retries.

---

## Repository Structure

```text
practice-desk/
├── backend/
│   ├── alembic/
│   ├── app/
│   ├── Dockerfile
│   ├── requirements-lite.txt
│   ├── requirements-ml.txt
│   └── requirements.txt
├── frontend/
│   ├── src/
│   ├── Dockerfile
│   └── vercel.json
├── tests/
├── fixtures/
├── HLD/
├── LLD/
├── evaluation/
├── .env.example
├── docker-compose.yml
├── pytest.ini
├── render.yaml
├── REQUIREMENTS_CHECKLIST.md
└── README.md
```

---

## Submission

**Live Demo**

https://practice-desk-six.vercel.app

**Public GitHub Repository**

https://github.com/kritikagupta22/practice-desk

**HLD**

`HLD/`

**LLD**

`LLD/`

**Evaluation**

`evaluation/evaluation.md`

The exact commit SHA submitted with the application should correspond to the final deployed revision.
