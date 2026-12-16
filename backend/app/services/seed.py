from sqlalchemy.orm import Session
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


if __name__ == "__main__":
    with SessionLocal() as session:
        summary = seed_demo_tenants(session)
        print("Seeded demo tenants:", summary)
