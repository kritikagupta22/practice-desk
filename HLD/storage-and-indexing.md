# Storage, OCR & Indexing Cost Trade-Offs

## 1. Cost & Storage Breakdown

| Asset | Prototype Choice | Production Choice | Trade-Off & Rationale |
|---|---|---|---|
| **Original files (PDF/PNG/JPEG)** | Local filesystem (`./storage_data`) behind `StorageBackend` | S3 / Cloudflare R2 with SSE-KMS & lifecycle policies | Never store blobs in Postgres; object storage is ~10x cheaper than RDS disk and supports multi-AZ durability. |
| **Page rendered images** | Rendered on demand (`GET /documents/{id}/pages/{n}/image`) | On-demand render + CDN/short-TTL cache for hot pages | Pre-rendering and storing 150-DPI PNGs for every page of a 24-page agreement bloats storage ~5–15x unnecessarily. |
| **Extracted text & structured JSON** | SQLite / Postgres `TEXT` & `JSONB` | PostgreSQL `TEXT` + `JSONB` (TOAST compressed) | Enables SQL filtering, full JSON export, provenance inspection, and exact lexical search without extra object round-trips. |
| **Embeddings (`384-d float32`)** | Deterministic 384-d hash (`EMBEDDING_BACKEND=hash`) in `<=512 MB` free prototype; `Vector(384)` on Neon Postgres | `pgvector` `Vector(384)` with HNSW index + `all-MiniLM-L6-v2` (`EMBEDDING_BACKEND=sentence_transformers`) | Both profiles write 384-d vectors to the identical `Vector(384)` schema: `hash` eliminates ~400–600 MB PyTorch RAM on free hosting while `all-MiniLM-L6-v2` adds semantic recall on `>=2 GB` nodes at 4x less storage than 1536-d API embeddings (\$0 embedding token cost). |
| **OCR compute** | Selective OCR (`tesseract` / `rapidocr`) | Selective OCR worker pool | **Why selective OCR matters**: Clean selectable PDFs (like the 24-page agreement or 7-page GST register) take ~30ms/page via `PyMuPDF` + `pdfplumber` vs ~1.5–3s/page + high CPU for image rendering + OCR. Selective OCR cuts OCR compute by ~70–85% and avoids introducing OCR typos into clean digital text. |
| **LLM calls** | `extractive_fallback` or configured Gemini Flash | Gemini Flash / gpt-4o-mini with chunked retrieval | Sending only top-8 retrieved chunks (~1.5K tokens) instead of an entire 24-page agreement (~15K+ tokens) reduces LLM cost & latency by ~90% and improves precision on buried clauses. |
| **Retrieval cache** | Redis with in-memory TTL LRU fallback | Managed Redis (Upstash / Elasticache) | Eliminates repeated embedding + pgvector queries on identical workspace questions; invalidated deterministically via `workspace.index_version`. |
