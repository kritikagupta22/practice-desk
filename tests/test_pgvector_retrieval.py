import sys
from sqlalchemy import create_engine
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.dialects.postgresql import psycopg as sa_psycopg
from sqlalchemy.orm import Session
from pgvector.sqlalchemy import Vector

from app.core.config import get_settings
from app.models.auth import ClientWorkspace, Firm, User
from app.models.documents import Document, DocumentChunk, DocumentStatus
from app.models.types import EmbeddingVector
from app.core.security import hash_password
from app.services.embeddings import embedding_service
from app.services.retrieval import _build_pg_vector_query, retrieve_workspace_evidence


def test_document_chunk_embedding_pgvector_metadata_and_comparator():
    col_type = DocumentChunk.__table__.c.embedding.type
    assert isinstance(col_type, EmbeddingVector)
    assert col_type.dim == 384
    assert col_type.comparator_factory is Vector.comparator_factory
    assert hasattr(DocumentChunk.embedding, "cosine_distance")

    pg_dialect = postgresql.dialect()
    sqlite_dialect = sqlite.dialect()
    assert pg_dialect.type_compiler_instance.process(col_type) == "VECTOR(384)"
    assert sqlite_dialect.type_compiler_instance.process(col_type) == "JSON"

    vec_384 = [0.01] * 384
    pg_bound = col_type._cached_bind_processor(pg_dialect)(vec_384)
    assert isinstance(pg_bound, str)
    assert pg_bound.startswith("[") and pg_bound.endswith("]")

    pg_loaded = col_type._cached_result_processor(pg_dialect, None)("[0.25,0.5]")
    assert pg_loaded == [0.25, 0.5]


def test_postgresql_vector_query_compiles_with_hash_embeddings_and_tenant_filters(monkeypatch):
    monkeypatch.setenv("EMBEDDING_BACKEND", "hash")
    monkeypatch.setenv("EMBEDDING_DIM", "384")
    get_settings.cache_clear()
    embedding_service.reset()

    q_emb = embedding_service.embed_query("Meridian steel supplier GSTIN")
    assert len(q_emb) == 384
    assert "torch" not in sys.modules
    assert "sentence_transformers" not in sys.modules

    mem_engine = create_engine("sqlite:///:memory:")
    with Session(mem_engine) as db:
        base_query = (
            db.query(DocumentChunk, Document)
            .join(Document, Document.id == DocumentChunk.document_id)
            .filter(
                DocumentChunk.firm_id == "firm-a",
                DocumentChunk.client_workspace_id == "ws-1",
                Document.firm_id == "firm-a",
                Document.client_workspace_id == "ws-1",
                Document.status == DocumentStatus.READY,
                Document.id == "doc-1",
            )
        )
        pg_query = _build_pg_vector_query(base_query, q_emb, 48)
        compiled = pg_query.statement.compile(dialect=sa_psycopg.dialect())
        sql_text = str(compiled)

        assert "document_chunks.embedding <=> %(" in sql_text
        assert "document_chunks.embedding IS NOT NULL" in sql_text
        assert "document_chunks.firm_id = " in sql_text
        assert "document_chunks.client_workspace_id = " in sql_text
        assert "documents.status = " in sql_text
        assert "LIMIT " in sql_text


def test_sqlite_fallback_retrieval_is_tenant_workspace_and_ready_scoped(test_env):
    from app.core.database import SessionLocal

    get_settings.cache_clear()
    embedding_service.reset()

    target_text = "Timber supplier Pioneer Lumber Yard GSTIN 29AABCP1234K1Z8 supplied timber."
    target_emb = embedding_service.embed_texts([target_text])[0]
    assert len(target_emb) == 384

    with SessionLocal() as db:
        u = User(email="retrieval_test@practicedesk.example", full_name="Test User", password_hash=hash_password("DemoPass123!"))
        db.add(u)
        db.flush()

        firm_a = Firm(name="Firm A", slug="firm-a-ret", created_by_user_id=u.id)
        firm_b = Firm(name="Firm B", slug="firm-b-ret", created_by_user_id=u.id)
        db.add_all([firm_a, firm_b])
        db.flush()

        ws_a1 = ClientWorkspace(firm_id=firm_a.id, name="Juniper", code="JUN")
        ws_a2 = ClientWorkspace(firm_id=firm_a.id, name="Meridian", code="MER")
        ws_b1 = ClientWorkspace(firm_id=firm_b.id, name="Harbor", code="HAR")
        db.add_all([ws_a1, ws_a2, ws_b1])
        db.flush()

        specs = [
            ("ready-a1.pdf", firm_a.id, ws_a1.id, DocumentStatus.READY, "hash1"),
            ("processing-a1.pdf", firm_a.id, ws_a1.id, DocumentStatus.PROCESSING, "hash2"),
            ("ready-a2.pdf", firm_a.id, ws_a2.id, DocumentStatus.READY, "hash3"),
            ("ready-b1.pdf", firm_b.id, ws_b1.id, DocumentStatus.READY, "hash4"),
        ]
        docs = []
        for fname, fid, wsid, st, h in specs:
            d = Document(
                firm_id=fid,
                client_workspace_id=wsid,
                uploaded_by_user_id=u.id,
                original_filename=fname,
                safe_filename=fname,
                storage_key=f"{fid}/{wsid}/{fname}",
                mime_type="application/pdf",
                file_size_bytes=1024,
                sha256=h * 16,
                status=st,
                detailed_stage=st.value,
            )
            docs.append(d)
            db.add(d)
        db.flush()

        for d in docs:
            db.add(
                DocumentChunk(
                    document_id=d.id,
                    firm_id=d.firm_id,
                    client_workspace_id=d.client_workspace_id,
                    page_number=1,
                    chunk_index=0,
                    content=target_text,
                    token_count=10,
                    embedding=target_emb,
                )
            )
        db.commit()

        res = retrieve_workspace_evidence(
            db=db,
            firm_id=firm_a.id,
            workspace=ws_a1,
            query="Who is the timber supplier and GSTIN?",
        )
        assert res["cache_status"] == "MISS"
        assert len(res["hits"]) == 1
        assert res["hits"][0].document_name == "ready-a1.pdf"
        assert "torch" not in sys.modules
        assert "sentence_transformers" not in sys.modules
