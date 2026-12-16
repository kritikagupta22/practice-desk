# Upload-to-Search Sequence Diagram

```mermaid
sequenceDiagram
    actor User
    participant API as FastAPI API
    participant Auth as 2-Level RBAC
    participant Store as Object Storage
    participant DB as PostgreSQL + pgvector
    participant Queue as Celery / Redis Queue
    participant Worker as Extraction & Indexing Worker
    participant Cache as Redis Cache

    User->>API: POST /api/clients/{ws_id}/documents (files)
    API->>Auth: Verify JWT + firm_id + client_workspace_id
    Auth-->>API: Authorized WorkspaceContext
    API->>API: Validate magic MIME, size, SHA-256 dedup
    API->>Store: Put bytes (firms/{firm_id}/workspaces/{ws_id}/{sha}_{name})
    API->>DB: Insert Document(QUEUED) + DocumentJob(QUEUED)
    API->>Queue: Enqueue job_id
    API-->>User: 202 Accepted (document.id, job.id, status=QUEUED)

    Queue->>Worker: Deliver job_id (per-firm concurrency guard)
    Worker->>DB: Update status=PROCESSING, stage=EXTRACTING
    Worker->>Store: Read raw bytes
    Worker->>Worker: PyMuPDF/pdfplumber; selective OCR if page text sparse
    Worker->>DB: Clear partial + save Pages, Tables, Invoices, Warnings
    Worker->>DB: Update stage=INDEXING
    Worker->>Worker: Structure-aware chunking + all-MiniLM-L6-v2 embeddings
    Worker->>DB: Clear partial + save DocumentChunks + Vector(384)
    Worker->>DB: Set READY + increment client_workspaces.index_version
    Worker-->>Queue: Ack job

    User->>API: POST /api/clients/{ws_id}/chat (question)
    API->>Auth: Verify JWT + workspace + session ownership
    API->>Cache: GET pd:rag:v1:firm=...:ws=...:idx=vN:...
    alt Cache MISS
        Cache-->>API: MISS
        API->>DB: Hybrid search (firm_id, ws_id, READY only)
        DB-->>API: Top evidence chunks
        API->>Cache: SETEX key (TTL)
    else Cache HIT
        Cache-->>API: Cached top evidence chunks
    end
    API->>API: Grounded answer + citation assembly
    API->>DB: Persist ChatMessage + Citations
    API-->>User: 200 OK (answer, citations[], cache_status=HIT|MISS)
```
