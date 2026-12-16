import re
from dataclasses import dataclass
from typing import Any, Optional
from app.services.extraction import ExtractedPage


@dataclass
class ChunkCandidate:
    page_number: int
    chunk_index: int
    section_heading: Optional[str]
    clause_title: Optional[str]
    parent_context: Optional[str]
    content: str
    token_count: int
    bbox_json: Optional[dict[str, Any]] = None
    metadata_json: Optional[dict[str, Any]] = None


_SECTION_RE = re.compile(r"^(\d{1,2}\.\s+[A-Z][^\n]{2,120})$")
_CLAUSE_RE = re.compile(r"^(\d{1,2}\.\d{1,2}\s+[A-Z][^\n]{2,120})$")


def _estimate_tokens(text: str) -> int:
    return max(1, len(text.split()))


def build_document_chunks(
    filename: str,
    doc_type: str,
    pages: list[ExtractedPage],
) -> list[ChunkCandidate]:
    """Build structure-aware chunks preserving section/clause headings, table headers, and page provenance."""
    chunks: list[ChunkCandidate] = []
    chunk_idx = 0

    for pg in pages:
        text = pg.normalized_text.strip()
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]

        # Track document-level / page-level parent context (first 2 header lines)
        page_banner = " | ".join(lines[:2]) if lines else filename

        # 1. Clause/section-aware splitting for agreements & structured prose
        has_clauses = any(_SECTION_RE.match(ln) or _CLAUSE_RE.match(ln) for ln in lines)
        if has_clauses:
            current_section: Optional[str] = None
            current_clause: Optional[str] = None
            buffer: list[str] = []

            def _flush():
                nonlocal chunk_idx
                body = "\n".join(buffer).strip()
                if not body:
                    return
                prefix_parts = [p for p in [current_section, current_clause] if p]
                prefix = " > ".join(prefix_parts)
                full_content = f"[{filename} | Page {pg.page_number}" + (f" | {prefix}" if prefix else "") + f"]\n{body}"
                chunks.append(
                    ChunkCandidate(
                        page_number=pg.page_number,
                        chunk_index=chunk_idx,
                        section_heading=current_section,
                        clause_title=current_clause,
                        parent_context=page_banner,
                        content=full_content,
                        token_count=_estimate_tokens(full_content),
                        bbox_json=pg.blocks[0].get("bbox") if pg.blocks else None,
                        metadata_json={"doc_type": doc_type, "kind": "clause"},
                    )
                )
                chunk_idx += 1
                buffer.clear()

            for ln in lines:
                if _SECTION_RE.match(ln):
                    _flush()
                    current_section = ln
                    current_clause = None
                    continue
                if _CLAUSE_RE.match(ln):
                    _flush()
                    current_clause = ln
                    continue
                buffer.append(ln)
                if sum(len(x) for x in buffer) > 1400:
                    _flush()
            _flush()
            continue

        # 2. Table-preserving chunks for registers / multi-row tables / invoices
        if pg.tables:
            # Add non-table header/summary text before the table header so party metadata is clean and rows aren't duplicated
            first_hdrs = [h.strip() for h in (pg.tables[0].get("headers") or []) if h and h.strip()]
            header_lines = []
            for idx_ln, ln in enumerate(lines):
                if first_hdrs and len(first_hdrs) >= 2 and ln.strip() == first_hdrs[0] and idx_ln + 1 < len(lines) and lines[idx_ln + 1].strip() == first_hdrs[1]:
                    break
                if len(header_lines) < 35:
                    header_lines.append(ln)
            if header_lines:
                hdr_body = "\n".join(header_lines)
                hdr_content = f"[{filename} | Page {pg.page_number} | Header & Parties]\n{hdr_body}"
                chunks.append(
                    ChunkCandidate(
                        page_number=pg.page_number,
                        chunk_index=chunk_idx,
                        section_heading="Header & Summary",
                        clause_title=None,
                        parent_context=page_banner,
                        content=hdr_content,
                        token_count=_estimate_tokens(hdr_content),
                        bbox_json=pg.blocks[0].get("bbox") if pg.blocks else None,
                        metadata_json={"doc_type": doc_type, "kind": "header"},
                    )
                )
                chunk_idx += 1

            for t_idx, tbl in enumerate(pg.tables):
                headers = tbl.get("headers", [])
                rows = tbl.get("rows", [])
                batch_size = 12
                for start in range(0, len(rows), batch_size):
                    batch = rows[start : start + batch_size]
                    row_strs = []
                    for r in batch:
                        named = r.get("named", {})
                        row_strs.append(" | ".join(f"{k}: {v}" for k, v in named.items() if v))
                    tbl_body = f"Table Headers: {' | '.join(headers)}\n" + "\n".join(row_strs)
                    tbl_content = f"[{filename} | Page {pg.page_number} | Table {t_idx + 1} Rows {start + 1}-{start + len(batch)}]\n{tbl_body}"
                    chunks.append(
                        ChunkCandidate(
                            page_number=pg.page_number,
                            chunk_index=chunk_idx,
                            section_heading=f"Table {t_idx + 1} (rows {start + 1}-{start + len(batch)})",
                            clause_title=None,
                            parent_context=page_banner,
                            content=tbl_content,
                            token_count=_estimate_tokens(tbl_content),
                            bbox_json=tbl.get("bbox"),
                            metadata_json={"doc_type": doc_type, "kind": "table_rows"},
                        )
                    )
                    chunk_idx += 1

            # Also include tail notes (summary/footer lines)
            if len(lines) > 35:
                tail_body = "\n".join(lines[-20:])
                tail_content = f"[{filename} | Page {pg.page_number} | Summary & Notes]\n{tail_body}"
                chunks.append(
                    ChunkCandidate(
                        page_number=pg.page_number,
                        chunk_index=chunk_idx,
                        section_heading="Summary & Notes",
                        clause_title=None,
                        parent_context=page_banner,
                        content=tail_content,
                        token_count=_estimate_tokens(tail_content),
                        bbox_json=pg.blocks[-1].get("bbox") if pg.blocks else None,
                        metadata_json={"doc_type": doc_type, "kind": "summary"},
                    )
                )
                chunk_idx += 1
            continue

        # 3. General prose / OCR pages: paragraph/window chunking with overlap
        if text:
            max_chars = 1100
            overlap = 180
            pos = 0
            part = 1
            while pos < len(text):
                end = min(len(text), pos + max_chars)
                if end < len(text):
                    nl = text.rfind("\n", pos + 400, end)
                    if nl > pos:
                        end = nl
                snippet = text[pos:end].strip()
                if snippet:
                    content = f"[{filename} | Page {pg.page_number} | Part {part}]\n{snippet}"
                    chunks.append(
                        ChunkCandidate(
                            page_number=pg.page_number,
                            chunk_index=chunk_idx,
                            section_heading=f"Page {pg.page_number}",
                            clause_title=None,
                            parent_context=page_banner,
                            content=content,
                            token_count=_estimate_tokens(content),
                            bbox_json=pg.blocks[0].get("bbox") if pg.blocks else None,
                            metadata_json={"doc_type": doc_type, "kind": "header" if part == 1 else "page_window"},
                        )
                    )
                    chunk_idx += 1
                    part += 1
                if end >= len(text):
                    break
                pos = max(end - overlap, pos + 1)

    return chunks
