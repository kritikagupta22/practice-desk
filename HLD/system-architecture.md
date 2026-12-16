# System Architecture & Multi-Tenant Boundaries

## 1. End-to-End Architecture Diagram

```mermaid
flowchart TB
    subgraph Browser["Client Browser (React + Vite + Tailwind)"]
        UI["Practice Desk SPA<br/>Active Firm & Client Context"]
    end

    subgraph API_Tier["Stateless API Tier (FastAPI + Gunicorn/Uvicorn)"]
        Auth["Auth & 2-Level RBAC Guard<br/>(firm_id + client_workspace_id)"]
        UploadAPI["Upload & Validation API<br/>(MIME magic bytes + SHA-256 dedup)"]
        InspectAPI["Extraction & File Stream API<br/>(Authorized proxy / signed URL)"]
        RAGAPI["Chat & Hybrid RAG API"]
    end

    subgraph Firm_Boundary["FIRM BOUNDARY (Tenant Level 1: firm_id)"]
        subgraph Workspace_Boundary["CLIENT WORKSPACE BOUNDARY (Tenant Level 2: client_workspace_id)"]
            ObjStore["S3-Compatible Object Storage<br/>firms/{firm_id}/workspaces/{ws_id}/{sha256}_{name}"]
            PG["PostgreSQL 16 + pgvector<br/>RLS / Tenant-indexed tables + Vector(384)"]
            RedisCache["Redis Cache<br/>Key: firm_id + ws_id + doc + idx_ver + model + q_hash"]
        end
    end

    subgraph Async_Tier["Asynchronous Queue & Worker Pools (Celery + Redis)"]
        Broker["Redis Broker + Fair-Scheduling Queues<br/>(per-firm concurrency semaphore)"]
        ExtWorker["Extraction Workers<br/>(PyMuPDF + pdfplumber)"]
        OCRWorker["Selective OCR Workers<br/>(Tesseract / RapidOCR + Pillow)"]
        IdxWorker["Embedding & Indexing Workers<br/>(all-MiniLM-L6-v2 -> pgvector)"]
    end

    subgraph Model_Tier["Model Dependencies"]
        EmbedModel["Local Sentence-Transformers<br/>all-MiniLM-L6-v2 (384-d)"]
        LLM["Configurable LLM Provider<br/>(Gemini / OpenAI-compatible / Extractive Fallback)"]
    end

    UI -->|"HTTPS + Bearer JWT"| Auth
    Auth --> UploadAPI
    Auth --> InspectAPI
    Auth --> RAGAPI

    UploadAPI -->|"Put bytes"| ObjStore
    UploadAPI -->|"Insert QUEUED doc + job"| PG
    UploadAPI -->|"Enqueue job_id"| Broker

    Broker --> ExtWorker
    ExtWorker -->|"Read raw bytes"| ObjStore
    ExtWorker -->|"Page text < threshold?"| OCRWorker
    OCRWorker --> ExtWorker
    ExtWorker -->|"Persist pages, tables, invoices, warnings"| PG
    ExtWorker --> IdxWorker
    IdxWorker -->|"Encode chunks"| EmbedModel
    IdxWorker -->|"Upsert DocumentChunks + bump index_version"| PG

    RAGAPI -->|"1. Check cache"| RedisCache
    RAGAPI -->|"2. Embed query"| EmbedModel
    RAGAPI -->|"3. Tenant + READY-only hybrid query"| PG
    RAGAPI -->|"4. Grounded answer (data != instructions)"| LLM
    InspectAPI -->|"Authorized fetch"| ObjStore
    InspectAPI -->|"Metadata / JSON export"| PG
```

## 2. Two-Level Tenant Isolation Boundaries

1. **Firm Boundary (`firm_id`)**:
   - Represents an accounting practice (multi-partner LLP or solo practice).
   - Enforced at authentication/membership lookup (`firm_memberships`), database queries, object storage key prefix (`firms/{firm_id}/...`), Redis cache keys, and per-firm worker concurrency limits.
   - Cross-firm requests are rejected with `403 Forbidden` regardless of role.

2. **Client Workspace Boundary (`client_workspace_id`)**:
   - Represents an individual business client inside a firm (e.g., *Juniper Transit*, *Meridian Venue Works*, *Cedar Fulfilment*).
   - `OWNER` and `ADMIN` roles can access all workspaces inside their own firm.
   - `ACCOUNTANT` and `CLIENT_USER` roles require explicit `workspace_memberships` rows matching both `firm_id` and `client_workspace_id`.
   - Every downstream resource (`documents`, `document_jobs`, `document_pages`, `extraction_warnings`, `invoices`, `invoice_line_items`, `document_chunks`, `chat_sessions`, `chat_messages`, `citations`, `cache keys`, and `/file` downloads) carries and validates both `firm_id` and `client_workspace_id`.
