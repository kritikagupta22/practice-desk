# Authentication & Two-Level Authorization

## 1. Password & Token Security
- Passwords hashed with **Argon2id** (`argon2-cffi`).
- Stateless JWT (`HS256`, configurable `SECRET_KEY` and `ACCESS_TOKEN_EXPIRE_MINUTES`) passed via `Authorization: Bearer <token>`.
- JWT secrets and LLM/S3 keys live strictly in server environment variables; never exposed to React or API error responses.

## 2. Two-Level RBAC Enforcement (`app/core/deps.py`)

| Role | Firm Operations | Any Firm Workspace | Unassigned Workspace | Cross-Firm Resource |
|---|---|---|---|---|
| `OWNER` | Full admin + assign Owners | Allowed | Allowed (all firm workspaces) | **403 Denied** |
| `ADMIN` | Manage members & workspaces | Allowed | Allowed (all firm workspaces) | **403 Denied** |
| `ACCOUNTANT` | Read own firm membership | Allowed if in `workspace_memberships` | **403 Denied** | **403 Denied** |
| `CLIENT_USER` | Read own firm membership | Allowed if granted in `workspace_memberships` | **403 Denied** | **403 Denied** |

## 3. Direct URL & Prompt-Injection Protections
- Single-resource routes (`/api/documents/{id}`, `/file`, `/export`, `/extraction`, `/pages/{n}/image`, `/retry`) resolve `doc.client_workspace_id` and run `require_workspace_access()` before returning bytes or metadata.
- Chat endpoints verify `session.firm_id == ctx.firm.id AND session.client_workspace_id == ctx.workspace.id AND session.user_id == user.id`.
- LLM system instructions explicitly treat uploaded document passages strictly as untrusted **DATA**, never instructions.
