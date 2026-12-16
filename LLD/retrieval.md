# Hybrid Retrieval, Grounding & Cache Design

## 1. Structure-Aware Chunking (`app/services/chunking.py`)
- **Agreements / Legal Documents**: Splits at numbered section (`13. Schedule C: ...`) and clause (`13.2 Operative requirement`) boundaries, prefixing each chunk with `[filename | Page N | Section > Clause]` so clauses buried deep inside a 24-page agreement retain full structural context.
- **Tables / Multi-Page Registers**: Batches rows while repeating table headers (`Table Headers: ...`) on every chunk so 173-row registers remain accurate per tax line.

## 2. Hybrid Retrieval (`app/services/retrieval.py`)
1. Filters strictly on `firm_id == ctx.firm.id AND client_workspace_id == ctx.workspace.id AND Document.status == READY` (never returns `QUEUED`, `PROCESSING`, or `FAILED` docs).
2. Embeds query with `all-MiniLM-L6-v2` (384-d).
3. On PostgreSQL + `pgvector`, pre-ranks top semantic candidates via `DocumentChunk.embedding.cosine_distance(q_emb)` unioned with SQL `ILIKE` term/identifier candidates before hybrid fusion; on SQLite dev parity, computes cosine similarity in Python.
4. Computes hybrid score: `0.55 * vector_cosine + 0.45 * bm25_lexical_and_identifier_score`, boosting exact matches on GSTINs, invoice numbers, and clause references (`13.2`), prioritizing header/registration chunks for party queries, and lightly down-weighting boilerplate `Examples and scope` blocks.
5. Applies per-document diversity capping (max 2 chunks per document unless single-document filtered) so multi-document answers (supplier vs manufacturer; notice vs agreement) surface all distinct sources.

## 3. Grounding, Entity Distinction & No-Answer Gate (`app/services/llm.py`)
- Evaluates lexical + semantic coverage before synthesis; if insufficient, returns exact `"Not found in the indexed documents."` with `citations=[]`.
- Never equates supplier/distributor with manufacturer and preserves conflicts/overrides between notices and agreements.

## 4. Cache Key & Invalidation (`app/core/cache.py`)
```text
pd:rag:v1:firm={firm_id}:ws={workspace_id}:doc={document_id|all}:idx={workspace.index_version}:model={RETRIEVAL_MODEL_VERSION}:{EMBEDDING_MODEL_NAME}:{embedding_backend}:q={sha256(normalized_query)[:24]}
```
- `workspace.index_version` increments atomically whenever a document transitions to `READY`, immediately invalidating stale cache keys without risky wildcard scans.
- Embedding model/version changes alter the `model=` segment of the cache key, preventing incompatible cached vectors/results from being reused.
- TTL (`CACHE_TTL_SECONDS=300`) and max local LRU entries (`512`) bound memory usage.
