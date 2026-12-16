"""Initial Practice Desk multi-tenant schema

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-16
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from app.models.types import EmbeddingVector, JSONType

revision: str = "0001_initial_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "users",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("email", sa.String(length=255), nullable=False, unique=True),
        sa.Column("full_name", sa.String(length=255), nullable=False),
        sa.Column("password_hash", sa.String(length=512), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_users_email", "users", ["email"])

    op.create_table(
        "firms",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("slug", sa.String(length=120), nullable=False, unique=True),
        sa.Column("is_solo_practice", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_by_user_id", sa.String(length=36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_firms_slug", "firms", ["slug"])

    op.create_table(
        "firm_memberships",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("firm_id", sa.String(length=36), sa.ForeignKey("firms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("firm_id", "user_id", name="uq_firm_membership_firm_user"),
    )
    op.create_index("ix_firm_membership_user_firm", "firm_memberships", ["user_id", "firm_id"])

    op.create_table(
        "client_workspaces",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("firm_id", sa.String(length=36), sa.ForeignKey("firms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("gstin", sa.String(length=64), nullable=True),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column("index_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("firm_id", "code", name="uq_workspace_firm_code"),
    )
    op.create_index("ix_workspace_firm_id", "client_workspaces", ["firm_id", "id"])

    op.create_table(
        "workspace_memberships",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("firm_id", sa.String(length=36), sa.ForeignKey("firms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("client_workspace_id", sa.String(length=36), sa.ForeignKey("client_workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("client_workspace_id", "user_id", name="uq_workspace_membership_ws_user"),
    )
    op.create_index("ix_ws_membership_firm_ws_user", "workspace_memberships", ["firm_id", "client_workspace_id", "user_id"])

    op.create_table(
        "documents",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("firm_id", sa.String(length=36), sa.ForeignKey("firms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("client_workspace_id", sa.String(length=36), sa.ForeignKey("client_workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("uploaded_by_user_id", sa.String(length=36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("original_filename", sa.String(length=512), nullable=False),
        sa.Column("safe_filename", sa.String(length=512), nullable=False),
        sa.Column("storage_key", sa.String(length=1024), nullable=False),
        sa.Column("mime_type", sa.String(length=128), nullable=False),
        sa.Column("file_size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("detailed_stage", sa.String(length=32), nullable=False),
        sa.Column("document_type", sa.String(length=64), nullable=True),
        sa.Column("failure_stage", sa.String(length=64), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("structured_data_json", JSONType(), nullable=True),
        sa.Column("index_version", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("client_workspace_id", "sha256", name="uq_doc_workspace_sha256"),
    )
    op.create_index("ix_doc_firm_ws_status", "documents", ["firm_id", "client_workspace_id", "status"])
    op.create_index("ix_documents_sha256", "documents", ["sha256"])

    op.create_table(
        "document_jobs",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("document_id", sa.String(length=36), sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("firm_id", sa.String(length=36), sa.ForeignKey("firms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("client_workspace_id", sa.String(length=36), sa.ForeignKey("client_workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("detailed_stage", sa.String(length=32), nullable=False),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_retries", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("simulate_transient_failures", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("simulate_stage", sa.String(length=32), nullable=True),
        sa.Column("celery_task_id", sa.String(length=128), nullable=True),
        sa.Column("failure_stage", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("attempt_history_json", JSONType(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_job_firm_ws_status", "document_jobs", ["firm_id", "client_workspace_id", "status"])

    op.create_table(
        "document_pages",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("document_id", sa.String(length=36), sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("firm_id", sa.String(length=36), sa.ForeignKey("firms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("client_workspace_id", sa.String(length=36), sa.ForeignKey("client_workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("extraction_method", sa.String(length=64), nullable=False),
        sa.Column("ocr_invoked", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("ocr_engine", sa.String(length=64), nullable=True),
        sa.Column("ocr_confidence", sa.Float(), nullable=True),
        sa.Column("page_width", sa.Float(), nullable=True),
        sa.Column("page_height", sa.Float(), nullable=True),
        sa.Column("rotation_applied", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("raw_text", sa.Text(), nullable=False),
        sa.Column("normalized_text", sa.Text(), nullable=False),
        sa.Column("blocks_json", JSONType(), nullable=True),
        sa.Column("tables_json", JSONType(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("document_id", "page_number", name="uq_doc_page_num"),
    )
    op.create_index("ix_page_firm_ws_doc", "document_pages", ["firm_id", "client_workspace_id", "document_id"])

    op.create_table(
        "extraction_warnings",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("document_id", sa.String(length=36), sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("firm_id", sa.String(length=36), sa.ForeignKey("firms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("client_workspace_id", sa.String(length=36), sa.ForeignKey("client_workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=True),
        sa.Column("warning_type", sa.String(length=64), nullable=False),
        sa.Column("severity", sa.String(length=32), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("source_text", sa.Text(), nullable=True),
        sa.Column("bbox_json", JSONType(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_warning_firm_ws_doc", "extraction_warnings", ["firm_id", "client_workspace_id", "document_id"])

    op.create_table(
        "invoices",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("document_id", sa.String(length=36), sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("firm_id", sa.String(length=36), sa.ForeignKey("firms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("client_workspace_id", sa.String(length=36), sa.ForeignKey("client_workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("document_subtype", sa.String(length=64), nullable=False),
        sa.Column("vendor_name", sa.String(length=255), nullable=True),
        sa.Column("vendor_gstin", sa.String(length=64), nullable=True),
        sa.Column("manufacturer_name", sa.String(length=255), nullable=True),
        sa.Column("manufacturer_gstin", sa.String(length=64), nullable=True),
        sa.Column("bill_to_name", sa.String(length=255), nullable=True),
        sa.Column("bill_to_gstin", sa.String(length=64), nullable=True),
        sa.Column("invoice_number", sa.String(length=128), nullable=True),
        sa.Column("reference_number", sa.String(length=128), nullable=True),
        sa.Column("invoice_date", sa.String(length=64), nullable=True),
        sa.Column("currency", sa.String(length=16), nullable=True),
        sa.Column("subtotal_amount", sa.Float(), nullable=True),
        sa.Column("tax_amount", sa.Float(), nullable=True),
        sa.Column("displayed_total", sa.Float(), nullable=True),
        sa.Column("calculated_line_total", sa.Float(), nullable=True),
        sa.Column("total_mismatch_flag", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("provenance_json", JSONType(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_invoice_firm_ws_doc", "invoices", ["firm_id", "client_workspace_id", "document_id"])

    op.create_table(
        "invoice_line_items",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("invoice_id", sa.String(length=36), sa.ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False),
        sa.Column("document_id", sa.String(length=36), sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("firm_id", sa.String(length=36), sa.ForeignKey("firms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("client_workspace_id", sa.String(length=36), sa.ForeignKey("client_workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("row_index", sa.Integer(), nullable=False),
        sa.Column("sku", sa.String(length=128), nullable=True),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("hsn", sa.String(length=64), nullable=True),
        sa.Column("quantity", sa.Float(), nullable=True),
        sa.Column("unit", sa.String(length=32), nullable=True),
        sa.Column("unit_price", sa.Float(), nullable=True),
        sa.Column("tax_rate", sa.String(length=32), nullable=True),
        sa.Column("amount", sa.Float(), nullable=True),
        sa.Column("source_text", sa.Text(), nullable=True),
        sa.Column("bbox_json", JSONType(), nullable=True),
    )
    op.create_index("ix_line_item_firm_ws_inv", "invoice_line_items", ["firm_id", "client_workspace_id", "invoice_id"])

    op.create_table(
        "document_chunks",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("document_id", sa.String(length=36), sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("firm_id", sa.String(length=36), sa.ForeignKey("firms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("client_workspace_id", sa.String(length=36), sa.ForeignKey("client_workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("section_heading", sa.String(length=512), nullable=True),
        sa.Column("clause_title", sa.String(length=512), nullable=True),
        sa.Column("parent_context", sa.Text(), nullable=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("bbox_json", JSONType(), nullable=True),
        sa.Column("embedding", EmbeddingVector(384), nullable=True),
        sa.Column("metadata_json", JSONType(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("document_id", "chunk_index", name="uq_doc_chunk_idx"),
    )
    op.create_index("ix_chunk_firm_ws_doc", "document_chunks", ["firm_id", "client_workspace_id", "document_id"])
    if bind.dialect.name == "postgresql":
        op.execute(
            "CREATE INDEX IF NOT EXISTS ix_document_chunks_embedding_hnsw "
            "ON document_chunks USING hnsw (embedding vector_cosine_ops)"
        )

    op.create_table(
        "chat_sessions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("firm_id", sa.String(length=36), sa.ForeignKey("firms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("client_workspace_id", sa.String(length=36), sa.ForeignKey("client_workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_chat_session_scope", "chat_sessions", ["firm_id", "client_workspace_id", "user_id"])

    op.create_table(
        "chat_messages",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("session_id", sa.String(length=36), sa.ForeignKey("chat_sessions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("firm_id", sa.String(length=36), sa.ForeignKey("firms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("client_workspace_id", sa.String(length=36), sa.ForeignKey("client_workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("cache_status", sa.String(length=16), nullable=True),
        sa.Column("retrieval_metadata_json", JSONType(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_chat_msg_scope", "chat_messages", ["firm_id", "client_workspace_id", "session_id"])

    op.create_table(
        "citations",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("message_id", sa.String(length=36), sa.ForeignKey("chat_messages.id", ondelete="CASCADE"), nullable=False),
        sa.Column("firm_id", sa.String(length=36), sa.ForeignKey("firms.id", ondelete="CASCADE"), nullable=False),
        sa.Column("client_workspace_id", sa.String(length=36), sa.ForeignKey("client_workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("document_id", sa.String(length=36), sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("document_name", sa.String(length=512), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("section_heading", sa.String(length=512), nullable=True),
        sa.Column("supporting_passage", sa.Text(), nullable=False),
        sa.Column("bbox_json", JSONType(), nullable=True),
        sa.Column("score", sa.Float(), nullable=True),
    )
    op.create_index("ix_citation_scope", "citations", ["firm_id", "client_workspace_id", "message_id"])


def downgrade() -> None:
    for tbl in [
        "citations",
        "chat_messages",
        "chat_sessions",
        "document_chunks",
        "invoice_line_items",
        "invoices",
        "extraction_warnings",
        "document_pages",
        "document_jobs",
        "documents",
        "workspace_memberships",
        "client_workspaces",
        "firm_memberships",
        "firms",
        "users",
    ]:
        op.drop_table(tbl)
