# Production Scaling, Fairness & Dependency Resilience

## 1. Explicit Production Sizing Assumptions
*(Design assumptions for capacity planning — not claims about the local prototype)*:
- **Firms (tenants)**: 1,500 accounting practices (ranging from solo CPAs to 200-seat firms)
- **Active accountants & client users**: 12,000 total users; ~1,800 concurrent active users during tax/GST filing windows
- **Client workspaces**: ~25,000 workspaces (~16 per firm average)
- **Daily ingest volume**: 120,000 documents/day (~600,000 pages/day; average 5 pages/document)
- **Peak upload rate**: 45 documents/second during quarter-end deadlines
- **Query / RAG rate**: 900 queries/minute (~15 QPS peak)

## 2. Prototype vs. Production Deployment Modes

- **Free Deployed Prototype (`<= 512 MB` RAM web container)**: Due to free-tier hosting memory constraints (512 MB on Render Free), the live demo profile uses `EMBEDDING_BACKEND=hash` (deterministic 384-d vectors without loading PyTorch/sentence-transformers), lazy single-instance RapidOCR, a bounded in-process background worker (`USE_IN_PROCESS_WORKER=true`, `IN_PROCESS_WORKER_CONCURRENCY=1`), Neon PostgreSQL (`pgvector`), Upstash Redis retrieval cache, and remote Gemini API calls. This keeps peak memory below 512 MB while retaining the full PostgreSQL/pgvector schema and hybrid lexical+vector pipeline.
- **Full Production Architecture (`>= 2 GB` RAM per node)**: Uses `INSTALL_ML_DEPS=true`, `EMBEDDING_BACKEND=sentence_transformers` (`all-MiniLM-L6-v2`), durable S3/R2 object storage, and separate horizontally scalable Celery worker pools connected via Redis/Celery.

## 3. Independently Scalable Components
- **Stateless API tier**: Horizontally autoscaled behind an L7 load balancer on CPU/request latency; handles auth, validation, object storage streaming, and chat orchestration without blocking on extraction.
- **Extraction & Table Workers (CPU-bound)**: Scaled independently on Celery queue depth for `extraction` queue (`PyMuPDF` + `pdfplumber`).
- **OCR Workers (Heavy CPU / memory)**: Isolated on a dedicated `ocr` worker pool with memory caps and timeouts so multi-page scanned PDFs never starve lightweight API or text-extraction jobs.
- **Embedding & Indexing Workers (Vector compute / GPU-optional)**: Batches chunk encoding (`all-MiniLM-L6-v2`) and writes to `pgvector`.
- **Query / RAG Service**: Stateless; reads from read-replicas of PostgreSQL + Redis cache.
- **PostgreSQL + pgvector**: Scaled vertically + read replicas for vector search + connection pooling (PgBouncer) + HNSW/IVFFlat vector indexes partitioned or filtered by `(firm_id, client_workspace_id)`.
- **Object Storage (S3/R2)**: Virtually unlimited horizontal durability and bandwidth.

## 4. Fairness & Noisy-Neighbor Protection
OCR and embedding generation are expensive. A single large firm uploading 50 multi-page scanned packets simultaneously must not starve smaller firms:
1. **Per-firm concurrency limit (`PER_FIRM_CONCURRENT_JOBS`)**: Enforced via `FirmConcurrencyLimiter` (backed by Redis semaphore in multi-worker production) capping active concurrent jobs per `firm_id`.
2. **Queue isolation / fair scheduling**: Separate Celery queues (`extract_fast`, `ocr_heavy`, `index_embed`) plus per-firm token-bucket rate limiting at the upload API.
3. **Configurable tenant quotas**: `MAX_UPLOAD_FILE_SIZE_BYTES` (25 MB), `MAX_BATCH_FILES` (20), `MAX_DOCUMENTS_PER_WORKSPACE` (50), `MAX_PDF_PAGES` (100).
4. **Global worker concurrency caps**: Worker `prefetch_multiplier=1` and `acks_late=True` prevent one worker from hoarding long OCR tasks.

## 5. Monitoring Signals & Alerts
| Signal | Target / Alert Threshold | Purpose |
|---|---|---|
| `queue_depth` per queue | Alert if > 500 for 5m | Autoscale Celery worker pools |
| `oldest_queued_job_age_seconds` | Alert if > 120s | Detect worker starvation or stalled broker |
| `ocr_latency_p95` | Track per page (~1.5–4s) | Spot oversized scans or Tesseract contention |
| `extraction_failure_rate` | Alert if > 5% (excluding bad user PDFs) | Detect parser regressions |
| `indexing_latency_p95` | Alert if > 10s | Monitor embedding model throughput |
| `retry_rate` | Alert if > 3% of jobs | Spot transient storage/DB/embedding instability |
| `retrieval_p95_latency` | Target < 250ms | Tune pgvector HNSW `ef_search` & indexes |
| `llm_latency_p95` & error rate | Timeout 30s; fallback alert | Trigger circuit-breaker / fallback mode |
| `cache_hit_rate` | Target > 30% on repeat queries | Verify Redis sizing & TTL efficiency |
| `db_connection_usage` | Alert > 80% of PgBouncer pool | Prevent connection exhaustion |

## 6. Dependency Failure Handling
- **OCR unavailable / slow**: Per-page timeout (`OCR_TIMEOUT_SECONDS`); finite retries with exponential backoff; transitions document cleanly to `FAILED` (`FAILED_EXTRACTION`) with explicit error stage — never marks incomplete documents `READY`.
- **Embedding model unavailable**: Retries up to `JOB_MAX_RETRIES`; if permanently unreachable, fails at `FAILED_INDEXING` (or uses documented fallback only when configured).
- **LLM API unavailable / slow**: Strict `LLM_TIMEOUT_SECONDS` timeout; automatically degrades gracefully to grounded `extractive_fallback` synthesis so citations and workspace Q&A remain functional without leaking errors or inventing facts.
- **Database unavailable**: Fast health-check failure, SQLAlchemy `pool_pre_ping=True`, and Celery late-ack retry so in-flight jobs re-queue safely upon DB recovery.
- **Redis unavailable**: Retrieval cache automatically degrades to per-process TTL+LRU memory cache while logging `CACHE HIT/MISS [memory]`; Celery broker failure raises `503` or falls back only in single-node dev mode.
