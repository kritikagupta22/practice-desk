# Database Schema (PostgreSQL + pgvector / SQLite Parity)

Managed via Alembic migrations (`backend/alembic/versions/0001_initial_schema.py`).

## Entity Relationship Diagram

```mermaid
erDiagram
    users ||--o{ firm_memberships : has
    firms ||--o{ firm_memberships : has
    firms ||--o{ client_workspaces : owns
    client_workspaces ||--o{ workspace_memberships : grants
    users ||--o{ workspace_memberships : assigned
    client_workspaces ||--o{ documents : contains
    documents ||--o{ document_jobs : tracks
    documents ||--o{ document_pages : extracts
    documents ||--o{ extraction_warnings : flags
    documents ||--o{ invoices : parses
    invoices ||--o{ invoice_line_items : contains
    documents ||--o{ document_chunks : indexes
    client_workspaces ||--o{ chat_sessions : scopes
    chat_sessions ||--o{ chat_messages : holds
    chat_messages ||--o{ citations : grounds
```

## Key Multi-Tenant Constraints & Indexes
- `firm_memberships`: `UNIQUE(firm_id, user_id)`, `INDEX(user_id, firm_id)`
- `client_workspaces`: `UNIQUE(firm_id, code)`, `INDEX(firm_id, id)`, column `index_version INT DEFAULT 1`
- `workspace_memberships`: `UNIQUE(client_workspace_id, user_id)`, `INDEX(firm_id, client_workspace_id, user_id)`
- `documents`: `UNIQUE(client_workspace_id, sha256)` (workspace-scoped content deduplication), `INDEX(firm_id, client_workspace_id, status)`
- `document_pages`: `UNIQUE(document_id, page_number)`, `INDEX(firm_id, client_workspace_id, document_id)`
- `document_chunks`: `UNIQUE(document_id, chunk_index)`, `INDEX(firm_id, client_workspace_id, document_id)`, `embedding Vector(384)` on PostgreSQL (`JSON` on SQLite)
- `invoice_line_items`: nullable `quantity`, `unit_price`, `amount` (`FLOAT`) so missing (`null`) never collapses to `0.0`
- `chat_sessions`: `INDEX(firm_id, client_workspace_id, user_id)`
