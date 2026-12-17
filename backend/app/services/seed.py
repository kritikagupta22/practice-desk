import argparse
import logging
from sqlalchemy.orm import Session
from app.core.cache import retrieval_cache
from app.core.database import SessionLocal
from app.core.security import hash_password
from app.models.auth import (
    ClientWorkspace,
    Firm,
    FirmMembership,
    FirmRole,
    User,
    WorkspaceMembership,
    WorkspaceRole,
)
from app.models.chat import ChatMessage, ChatSession, Citation
from app.models.documents import (
    Document,
    DocumentChunk,
    DocumentJob,
    DocumentPage,
    ExtractionWarning,
    Invoice,
    InvoiceLineItem,
)
from app.services.storage import get_storage_backend

logger = logging.getLogger("practice_desk.seed")

DEMO_FIRM_SLUGS = ("apex-ledger-llp", "summit-tax-associates")
DEMO_WORKSPACE_CODES: dict[str, tuple[str, ...]] = {
    "apex-ledger-llp": ("JUNIPER-01", "MERIDIAN-02", "CEDAR-03"),
    "summit-tax-associates": ("HARBOR-01",),
}


def _get_or_create_user(db: Session, email: str, full_name: str, password: str) -> User:
    u = db.query(User).filter(User.email == email.lower()).first()
    if not u:
        u = User(email=email.lower(), full_name=full_name, password_hash=hash_password(password))
        db.add(u)
        db.flush()
    return u


def _get_or_create_firm(db: Session, slug: str, name: str, owner: User) -> Firm:
    f = db.query(Firm).filter(Firm.slug == slug).first()
    if not f:
        f = Firm(slug=slug, name=name, is_solo_practice=False, created_by_user_id=owner.id)
        db.add(f)
        db.flush()
    return f


def _ensure_firm_member(db: Session, firm: Firm, user: User, role: FirmRole):
    m = db.query(FirmMembership).filter(FirmMembership.firm_id == firm.id, FirmMembership.user_id == user.id).first()
    if not m:
        db.add(FirmMembership(firm_id=firm.id, user_id=user.id, role=role))
        db.flush()


def _get_or_create_ws(db: Session, firm: Firm, code: str, name: str, description: str) -> ClientWorkspace:
    ws = db.query(ClientWorkspace).filter(ClientWorkspace.firm_id == firm.id, ClientWorkspace.code == code).first()
    if not ws:
        ws = ClientWorkspace(firm_id=firm.id, code=code, name=name, description=description)
        db.add(ws)
        db.flush()
    return ws


def _ensure_ws_member(db: Session, firm: Firm, ws: ClientWorkspace, user: User, role: WorkspaceRole):
    wm = (
        db.query(WorkspaceMembership)
        .filter(
            WorkspaceMembership.firm_id == firm.id,
            WorkspaceMembership.client_workspace_id == ws.id,
            WorkspaceMembership.user_id == user.id,
        )
        .first()
    )
    if not wm:
        db.add(WorkspaceMembership(firm_id=firm.id, client_workspace_id=ws.id, user_id=user.id, role=role))
        db.flush()


def seed_demo_tenants(db: Session) -> dict:
    """Create two independent demo firms with workspaces and role assignments (no fake documents)."""
    owner_a = _get_or_create_user(db, "owner.a@practicedesk.example", "Aarav Mehta (Firm A Owner)", "DemoPass123!")
    alice_a = _get_or_create_user(db, "alice.a@practicedesk.example", "Alice Rao (Firm A Accountant)", "DemoPass123!")
    bob_a = _get_or_create_user(db, "bob.a@practicedesk.example", "Bob Nair (Firm A Meridian-Only)", "DemoPass123!")
    client_juniper = _get_or_create_user(db, "client.juniper@practicedesk.example", "Juniper Client Contact", "DemoPass123!")

    owner_b = _get_or_create_user(db, "owner.b@practicedesk.example", "Priya Sharma (Firm B Owner)", "DemoPass123!")

    firm_a = _get_or_create_firm(db, "apex-ledger-llp", "Apex Ledger LLP (Firm A)", owner_a)
    firm_b = _get_or_create_firm(db, "summit-tax-associates", "Summit Tax Associates (Firm B)", owner_b)

    _ensure_firm_member(db, firm_a, owner_a, FirmRole.OWNER)
    _ensure_firm_member(db, firm_a, alice_a, FirmRole.ACCOUNTANT)
    _ensure_firm_member(db, firm_a, bob_a, FirmRole.ACCOUNTANT)
    _ensure_firm_member(db, firm_a, client_juniper, FirmRole.CLIENT_USER)
    _ensure_firm_member(db, firm_b, owner_b, FirmRole.OWNER)

    ws_juniper = _get_or_create_ws(db, firm_a, "JUNIPER-01", "Juniper Transit", "Logistics & fleet client workspace")
    ws_meridian = _get_or_create_ws(db, firm_a, "MERIDIAN-02", "Meridian Venue Works", "Venue fabrication & GST filing client")
    ws_cedar = _get_or_create_ws(db, firm_a, "CEDAR-03", "Cedar Fulfilment", "Cold-chain warehousing & vendor contracts")
    ws_harbor = _get_or_create_ws(db, firm_b, "HARBOR-01", "Harbor Retail Group", "Independent Firm B client workspace")

    # Alice assigned to Juniper & Cedar (NOT Meridian)
    _ensure_ws_member(db, firm_a, ws_juniper, alice_a, WorkspaceRole.ACCOUNTANT)
    _ensure_ws_member(db, firm_a, ws_cedar, alice_a, WorkspaceRole.ACCOUNTANT)
    # Bob assigned ONLY to Meridian (unassigned for Juniper & Cedar)
    _ensure_ws_member(db, firm_a, ws_meridian, bob_a, WorkspaceRole.ACCOUNTANT)
    # Juniper client user granted ONLY to Juniper Transit
    _ensure_ws_member(db, firm_a, ws_juniper, client_juniper, WorkspaceRole.CLIENT_USER)

    db.commit()
    return {
        "firms": [
            {"id": firm_a.id, "name": firm_a.name},
            {"id": firm_b.id, "name": firm_b.name},
        ],
        "workspaces": [
            {"id": ws_juniper.id, "name": ws_juniper.name, "firm_id": firm_a.id},
            {"id": ws_meridian.id, "name": ws_meridian.name, "firm_id": firm_a.id},
            {"id": ws_cedar.id, "name": ws_cedar.name, "firm_id": firm_a.id},
            {"id": ws_harbor.id, "name": ws_harbor.name, "firm_id": firm_b.id},
        ],
    }


def user_is_demo_firm_admin(db: Session, user: User) -> bool:
    """Return True only if user holds OWNER or ADMIN membership on a known seeded demo firm."""
    demo_firm_ids = [
        row[0]
        for row in db.query(Firm.id).filter(Firm.slug.in_(DEMO_FIRM_SLUGS)).all()
    ]
    if not demo_firm_ids:
        return False
    membership = (
        db.query(FirmMembership)
        .filter(
            FirmMembership.user_id == user.id,
            FirmMembership.firm_id.in_(demo_firm_ids),
            FirmMembership.role.in_([FirmRole.OWNER, FirmRole.ADMIN]),
        )
        .first()
    )
    return membership is not None


def reset_demo_workspaces(db: Session) -> dict:
    """
    Safely delete documents, jobs, extracted records, chunks, chats, citations, caches,
    and backing storage objects inside the known seeded demo workspaces ONLY.
    Preserves all firms, users, workspaces, memberships, roles, and RBAC assignments.
    """
    demo_firms = db.query(Firm).filter(Firm.slug.in_(DEMO_FIRM_SLUGS)).all()
    target_workspaces: list[ClientWorkspace] = []
    for firm in demo_firms:
        allowed_codes = DEMO_WORKSPACE_CODES.get(firm.slug, ())
        if not allowed_codes:
            continue
        wss = (
            db.query(ClientWorkspace)
            .filter(
                ClientWorkspace.firm_id == firm.id,
                ClientWorkspace.code.in_(allowed_codes),
            )
            .all()
        )
        target_workspaces.extend(wss)

    ws_ids = [ws.id for ws in target_workspaces]
    if not ws_ids:
        return {
            "reset": True,
            "workspaces_reset": [],
            "deleted_counts": {},
            "storage_objects_attempted": 0,
            "storage_objects_deleted": 0,
            "storage_errors": 0,
            "preserved": {"demo_firms": len(demo_firms), "demo_workspaces": 0},
        }

    # Collect storage keys belonging exclusively to documents inside the demo workspaces
    doc_key_rows = (
        db.query(Document.id, Document.storage_key)
        .filter(Document.client_workspace_id.in_(ws_ids))
        .all()
    )
    storage_keys = sorted({key for _, key in doc_key_rows if key})

    deleted_counts: dict[str, int] = {}
    deleted_counts["citations"] = int(
        db.query(Citation).filter(Citation.client_workspace_id.in_(ws_ids)).delete(synchronize_session=False) or 0
    )
    deleted_counts["chat_messages"] = int(
        db.query(ChatMessage).filter(ChatMessage.client_workspace_id.in_(ws_ids)).delete(synchronize_session=False) or 0
    )
    deleted_counts["chat_sessions"] = int(
        db.query(ChatSession).filter(ChatSession.client_workspace_id.in_(ws_ids)).delete(synchronize_session=False) or 0
    )
    deleted_counts["document_chunks"] = int(
        db.query(DocumentChunk).filter(DocumentChunk.client_workspace_id.in_(ws_ids)).delete(synchronize_session=False) or 0
    )
    deleted_counts["invoice_line_items"] = int(
        db.query(InvoiceLineItem).filter(InvoiceLineItem.client_workspace_id.in_(ws_ids)).delete(synchronize_session=False) or 0
    )
    deleted_counts["invoices"] = int(
        db.query(Invoice).filter(Invoice.client_workspace_id.in_(ws_ids)).delete(synchronize_session=False) or 0
    )
    deleted_counts["extraction_warnings"] = int(
        db.query(ExtractionWarning).filter(ExtractionWarning.client_workspace_id.in_(ws_ids)).delete(synchronize_session=False) or 0
    )
    deleted_counts["document_pages"] = int(
        db.query(DocumentPage).filter(DocumentPage.client_workspace_id.in_(ws_ids)).delete(synchronize_session=False) or 0
    )
    deleted_counts["document_jobs"] = int(
        db.query(DocumentJob).filter(DocumentJob.client_workspace_id.in_(ws_ids)).delete(synchronize_session=False) or 0
    )
    deleted_counts["documents"] = int(
        db.query(Document).filter(Document.client_workspace_id.in_(ws_ids)).delete(synchronize_session=False) or 0
    )

    for ws in target_workspaces:
        ws.index_version = int(ws.index_version or 1) + 1

    db.commit()

    cache_entries_cleared = retrieval_cache.invalidate_workspaces(ws_ids)

    storage = get_storage_backend()
    storage_deleted = 0
    storage_errors = 0
    for key in storage_keys:
        try:
            storage.delete(key)
            storage_deleted += 1
        except Exception as exc:
            storage_errors += 1
            logger.warning("Failed deleting demo storage key %s: %s", key, type(exc).__name__)

    return {
        "reset": True,
        "workspaces_reset": [
            {"id": ws.id, "firm_id": ws.firm_id, "code": ws.code, "name": ws.name, "index_version": ws.index_version}
            for ws in target_workspaces
        ],
        "deleted_counts": deleted_counts,
        "cache_entries_cleared": cache_entries_cleared,
        "storage_objects_attempted": len(storage_keys),
        "storage_objects_deleted": storage_deleted,
        "storage_errors": storage_errors,
        "preserved": {
            "demo_firms": len(demo_firms),
            "demo_workspaces": len(target_workspaces),
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Seed or reset Practice Desk demo workspaces")
    parser.add_argument("--reset", action="store_true", help="Reset demo workspace documents, jobs, chunks, and chats")
    args = parser.parse_args()
    with SessionLocal() as session:
        if args.reset:
            summary = reset_demo_workspaces(session)
            print("Reset demo workspaces:", summary)
        else:
            summary = seed_demo_tenants(session)
            print("Seeded demo tenants:", summary)
