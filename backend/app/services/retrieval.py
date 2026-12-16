import logging
import math
import re
from collections import Counter
from dataclasses import asdict, dataclass
from typing import Any, Optional
from sqlalchemy import or_
from sqlalchemy.orm import Session
from app.core.cache import build_retrieval_cache_key, retrieval_cache
from app.core.config import get_settings
from app.models.auth import ClientWorkspace
from app.models.documents import Document, DocumentChunk, DocumentStatus
from app.services.embeddings import cosine_similarity, embedding_service

logger = logging.getLogger("practice_desk.retrieval")

_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "does", "do", "did", "for",
    "from", "has", "have", "how", "in", "is", "it", "its", "of", "on", "or",
    "our", "the", "their", "them", "these", "this", "to", "was", "were", "what",
    "when", "where", "which", "who", "whose", "will", "with", "within", "about",
    "between", "into", "any", "all", "can", "could", "should", "would", "there",
    "they", "we", "you", "your", "please", "tell", "show", "give", "find",
}


@dataclass
class RetrievedChunkHit:
    chunk_id: str
    document_id: str
    document_name: str
    document_type: Optional[str]
    page_number: int
    section_heading: Optional[str]
    clause_title: Optional[str]
    parent_context: Optional[str]
    content: str
    bbox_json: Optional[dict[str, Any]]
    vector_score: float
    lexical_score: float
    combined_score: float
    matched_terms: list[str]


def extract_query_terms(query: str) -> list[str]:
    tokens = re.findall(r"[A-Za-z0-9][A-Za-z0-9\-/]{1,40}", query.lower())
    return [t for t in tokens if t not in _STOPWORDS and len(t) >= 2]


def _lexical_score(
    query: str,
    query_terms: list[str],
    content: str,
    doc_freq: Counter[str],
    total_docs: int,
) -> tuple[float, list[str]]:
    if not query_terms or not content:
        return 0.0, []
    low = content.lower()
    content_tokens = Counter(re.findall(r"[A-Za-z0-9][A-Za-z0-9\-/]{1,40}", low))

    matched: list[str] = []
    idf_matched = 0.0
    idf_total = 0.0
    for term in set(query_terms):
        df = doc_freq.get(term, 0)
        idf = math.log(1.0 + (total_docs + 1.0) / (df + 0.5))
        idf_total += idf
        tf = content_tokens.get(term, 0)
        if tf == 0 and len(term) >= 4 and term in low:
            tf = 1
        if tf > 0:
            matched.append(term)
            tf_sat = (tf * 1.8) / (tf + 0.8)
            idf_matched += idf * tf_sat

    base_score = idf_matched / max(idf_total, 1e-6)

    # Exact identifier / phrase boost (GSTIN, invoice no, section code, multi-word phrase)
    identifiers = re.findall(r"\b[A-Z0-9]{2,6}[-/][A-Z0-9\-]{2,20}\b|\b\d{2}[A-Z0-9]{8,15}\b|\b\d{1,2}\.\d{1,2}\b", query)
    id_boost = 0.0
    for ident in identifiers:
        if ident.lower() in low:
            id_boost += 0.35

    # Multi-word bigram boost
    q_words = [w for w in query_terms if len(w) >= 3]
    bigram_hits = 0
    for i in range(len(q_words) - 1):
        if f"{q_words[i]} {q_words[i + 1]}" in low:
            bigram_hits += 1
    phrase_boost = min(0.25, bigram_hits * 0.1)

    return min(1.5, base_score + id_boost + phrase_boost), sorted(matched)


def _build_pg_vector_query(chunk_query, q_emb: list[float], limit: int):
    return (
        chunk_query.filter(DocumentChunk.embedding.isnot(None))
        .order_by(DocumentChunk.embedding.cosine_distance(q_emb))
        .limit(limit)
    )


def retrieve_workspace_evidence(
    db: Session,
    firm_id: str,
    workspace: ClientWorkspace,
    query: str,
    document_id: Optional[str] = None,
    top_k: Optional[int] = None,
) -> dict[str, Any]:
    settings = get_settings()
    k = top_k or settings.TOP_K_RETRIEVAL
    model_sig = f"{settings.RETRIEVAL_MODEL_VERSION}:{settings.EMBEDDING_MODEL_NAME}:{embedding_service.backend_label}"
    cache_key = build_retrieval_cache_key(
        firm_id=firm_id,
        workspace_id=workspace.id,
        query=query,
        document_id=document_id,
        index_version=workspace.index_version,
        retrieval_model_version=model_sig,
    )

    cached = retrieval_cache.get_json(cache_key)
    if cached is not None:
        return {
            "cache_status": "HIT",
            "cache_backend": retrieval_cache.backend_name,
            "cache_key": cache_key,
            "index_version": workspace.index_version,
            "hits": [RetrievedChunkHit(**h) for h in cached["hits"]],
        }

    # Strictly filter to authorized firm, workspace, and READY documents only
    chunk_query = (
        db.query(DocumentChunk, Document)
        .join(Document, Document.id == DocumentChunk.document_id)
        .filter(
            DocumentChunk.firm_id == firm_id,
            DocumentChunk.client_workspace_id == workspace.id,
            Document.firm_id == firm_id,
            Document.client_workspace_id == workspace.id,
            Document.status == DocumentStatus.READY,
        )
    )
    if document_id:
        chunk_query = chunk_query.filter(Document.id == document_id)

    q_terms = extract_query_terms(query)
    q_emb = embedding_service.embed_query(query)

    # On PostgreSQL + pgvector, pre-rank top semantic candidates via native vector distance (<=>)
    # combined with lexical ILIKE identifier/term candidates before hybrid fusion.
    bind = db.get_bind()
    is_pg = bool(bind is not None and bind.dialect.name == "postgresql")
    if is_pg:
        if any(q_emb):
            vec_rows = _build_pg_vector_query(chunk_query, q_emb, max(48, k * 6)).all()
        else:
            vec_rows = []
        lex_terms = [t for t in set(q_terms) if len(t) >= 3][:12]
        if lex_terms:
            lex_rows = (
                chunk_query.filter(or_(*(DocumentChunk.content.ilike(f"%{t}%") for t in lex_terms)))
                .limit(48)
                .all()
            )
        else:
            lex_rows = []
        seen_ids = set()
        rows = []
        for ch, doc in vec_rows + lex_rows:
            if ch.id not in seen_ids:
                seen_ids.add(ch.id)
                rows.append((ch, doc))
    else:
        rows = chunk_query.all()

    if not rows:
        result_payload = {"hits": []}
        retrieval_cache.set_json(cache_key, result_payload)
        return {
            "cache_status": "MISS",
            "cache_backend": retrieval_cache.backend_name,
            "cache_key": cache_key,
            "index_version": workspace.index_version,
            "hits": [],
        }

    # Document frequency across candidate chunks for BM25-style IDF weighting
    doc_freq: Counter[str] = Counter()
    for ch, _ in rows:
        low = ch.content.lower()
        for t in set(q_terms):
            if t in low:
                doc_freq[t] += 1

    q_low = query.lower()
    is_party_query = any(w in q_low for w in ("who", "supplier", "supplied", "manufacturer", "manufactured", "gstin", "vendor", "seller", "distributor"))
    q_identifiers = re.findall(r"\b[A-Z]{1,6}[-/][A-Z0-9\-]{2,20}\b|\b\d{2}[A-Z]{3,6}[A-Z0-9]{4,12}\b|\b\d{1,2}\.\d{1,2}\b", query)

    scored: list[RetrievedChunkHit] = []
    total_chunks = len(rows)
    for ch, doc in rows:
        vec_sim = cosine_similarity(q_emb, ch.embedding or []) if ch.embedding else 0.0
        vec_norm = max(0.0, (vec_sim + 1.0) / 2.0) if vec_sim < 0 else vec_sim
        lex, matched_terms = _lexical_score(query, q_terms, ch.content, doc_freq, total_chunks)
        combined = (0.55 * vec_norm) + (0.45 * lex)

        # Boost chunks that contain exact document/invoice/GSTIN/clause identifiers asked for in the query
        ch_low = ch.content.lower()
        if q_identifiers and any(ident.lower() in ch_low for ident in q_identifiers):
            combined += 0.45

        # Penalize purely boilerplate sections when operative/substantive matches exist
        low_sec = ((ch.section_heading or "") + " " + (ch.clause_title or "")).lower()
        if "examples and scope" in low_sec or "responsibilities at handoff" in low_sec:
            combined *= 0.85
        if "operative requirement" in low_sec or "schedule" in low_sec:
            combined *= 1.12
        meta_kind = (ch.metadata_json or {}).get("kind")
        if is_party_query:
            if meta_kind == "header" or doc.document_type == "registration_certificate":
                combined = (combined * 1.65) + 0.18
            elif meta_kind == "table_rows":
                combined *= 0.72

        scored.append(
            RetrievedChunkHit(
                chunk_id=ch.id,
                document_id=doc.id,
                document_name=doc.original_filename,
                document_type=doc.document_type,
                page_number=ch.page_number,
                section_heading=ch.section_heading,
                clause_title=ch.clause_title,
                parent_context=ch.parent_context,
                content=ch.content,
                bbox_json=ch.bbox_json,
                vector_score=round(float(vec_sim), 4),
                lexical_score=round(float(lex), 4),
                combined_score=round(float(combined), 4),
                matched_terms=matched_terms,
            )
        )

    scored.sort(key=lambda h: h.combined_score, reverse=True)

    # Diversity-aware selection: cap chunks per document unless single-doc query so multi-doc evidence appears
    selected: list[RetrievedChunkHit] = []
    if document_id:
        selected = scored[:k]
    else:
        per_doc_counts: Counter[str] = Counter()
        overflow: list[RetrievedChunkHit] = []
        for hit in scored:
            if per_doc_counts[hit.document_id] < 2:
                selected.append(hit)
                per_doc_counts[hit.document_id] += 1
            else:
                overflow.append(hit)
            if len(selected) >= k:
                break
        if len(selected) < k:
            selected.extend(overflow[: k - len(selected)])

    retrieval_cache.set_json(cache_key, {"hits": [asdict(h) for h in selected]})
    return {
        "cache_status": "MISS",
        "cache_backend": retrieval_cache.backend_name,
        "cache_key": cache_key,
        "index_version": workspace.index_version,
        "hits": selected,
    }
