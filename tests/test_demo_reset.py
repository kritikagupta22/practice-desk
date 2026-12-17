import pymupdf as fitz
from botocore.exceptions import ClientError

from tests.conftest import FIXTURES_ROOT, wait_for_doc_terminal


def _make_pdf_bytes(text: str) -> bytes:
    doc = fitz.open()
    pg = doc.new_page()
    pg.insert_text((72, 72), text)
    b = doc.tobytes()
    doc.close()
    return b


def test_demo_reset_authorization_storage_cache_and_preservation(test_env, monkeypatch):
    client = test_env
    seeded = client.post("/api/system/seed-demo").json()
    juniper = next(w for w in seeded["workspaces"] if w["name"] == "Juniper Transit")
    meridian = next(w for w in seeded["workspaces"] if w["name"] == "Meridian Venue Works")
    harbor = next(w for w in seeded["workspaces"] if w["name"] == "Harbor Retail Group")

    owner_a = client.post("/api/auth/login", json={"email": "owner.a@practicedesk.example", "password": "DemoPass123!"}).json()
    alice_a = client.post("/api/auth/login", json={"email": "alice.a@practicedesk.example", "password": "DemoPass123!"}).json()
    bob_a = client.post("/api/auth/login", json={"email": "bob.a@practicedesk.example", "password": "DemoPass123!"}).json()
    client_j = client.post("/api/auth/login", json={"email": "client.juniper@practicedesk.example", "password": "DemoPass123!"}).json()
    owner_b = client.post("/api/auth/login", json={"email": "owner.b@practicedesk.example", "password": "DemoPass123!"}).json()

    hdr_owner_a = {"Authorization": f"Bearer {owner_a['access_token']}"}
    hdr_alice = {"Authorization": f"Bearer {alice_a['access_token']}"}
    hdr_bob = {"Authorization": f"Bearer {bob_a['access_token']}"}
    hdr_client_j = {"Authorization": f"Bearer {client_j['access_token']}"}
    hdr_owner_b = {"Authorization": f"Bearer {owner_b['access_token']}"}

    # Custom non-demo firm & workspace must NOT be touched by demo reset
    custom_signup = client.post(
        "/api/auth/signup",
        json={
            "email": "custom.owner@otherfirm.example",
            "password": "CustomPassword123!",
            "full_name": "Custom Owner",
            "practice_name": "Private Custom CPA",
            "is_solo_practice": True,
        },
    ).json()
    hdr_custom = {"Authorization": f"Bearer {custom_signup['access_token']}"}
    custom_ws = client.post(
        "/api/clients",
        headers=hdr_custom,
        json={"firm_id": custom_signup["firms"][0]["id"], "name": "Private Client", "code": "PRIV-01"},
    ).json()
    up_custom = client.post(
        f"/api/clients/{custom_ws['id']}/documents",
        headers=hdr_custom,
        files=[("files", ("private_invoice.pdf", _make_pdf_bytes("TAX INVOICE\nSUPPLIER: Private Vendor\nAmount: 100"), "application/pdf"))],
    ).json()
    custom_doc_id = up_custom["results"][0]["document"]["id"]
    wait_for_doc_terminal(client, custom_signup["access_token"], custom_doc_id)

    # Upload READY invoice (with invoice rows/warnings), FAILED corrupted PDF, and Harbor doc into demo workspaces
    up_j = client.post(
        f"/api/clients/{juniper['id']}/documents",
        headers=hdr_owner_a,
        files=[("files", ("01_steel_tax_invoice.pdf", (FIXTURES_ROOT / "01_Juniper_Transit" / "01_steel_tax_invoice.pdf").read_bytes(), "application/pdf"))],
    ).json()
    j_doc_id = up_j["results"][0]["document"]["id"]
    wait_for_doc_terminal(client, owner_a["access_token"], j_doc_id)

    up_bad = client.post(
        f"/api/clients/{meridian['id']}/documents",
        headers=hdr_owner_a,
        files=[("files", ("corrupted.pdf", (FIXTURES_ROOT / "04_OCR_And_Recovery" / "corrupted_invoice_expected_failure.pdf").read_bytes(), "application/pdf"))],
    ).json()
    wait_for_doc_terminal(client, owner_a["access_token"], up_bad["results"][0]["document"]["id"])

    up_h = client.post(
        f"/api/clients/{harbor['id']}/documents",
        headers=hdr_owner_b,
        files=[("files", ("harbor.pdf", _make_pdf_bytes("Harbor vendor Alpha Supply total 500"), "application/pdf"))],
    ).json()
    wait_for_doc_terminal(client, owner_b["access_token"], up_h["results"][0]["document"]["id"])

    # Inject a stuck PROCESSING job + doc to verify reset cleans stuck jobs cleanly
    from app.core.database import SessionLocal
    from app.models.auth import ClientWorkspace, Firm, FirmMembership, User, WorkspaceMembership
    from app.models.chat import ChatMessage, ChatSession, Citation
    from app.models.documents import (
        Document,
        DocumentChunk,
        DocumentJob,
        DocumentPage,
        DocumentStatus,
        ExtractionWarning,
        Invoice,
        InvoiceLineItem,
        ProcessingStage,
    )
    from app.services.storage import S3StorageBackend, get_storage_backend

    with SessionLocal() as db:
        stuck_doc = Document(
            firm_id=juniper["firm_id"],
            client_workspace_id=juniper["id"],
            uploaded_by_user_id=owner_a["user"]["id"],
            original_filename="stuck.pdf",
            safe_filename="stuck.pdf",
            storage_key=f"firms/{juniper['firm_id']}/workspaces/{juniper['id']}/deadbeef_stuck.pdf",
            mime_type="application/pdf",
            file_size_bytes=512,
            sha256="deadbeef" * 8,
            status=DocumentStatus.PROCESSING,
            detailed_stage=ProcessingStage.EXTRACTING,
        )
        db.add(stuck_doc)
        db.flush()
        db.add(
            DocumentJob(
                document_id=stuck_doc.id,
                firm_id=juniper["firm_id"],
                client_workspace_id=juniper["id"],
                status=DocumentStatus.PROCESSING,
                detailed_stage=ProcessingStage.EXTRACTING,
            )
        )
        db.commit()

    # Warm RAG query + cache HIT on Juniper before reset
    q1 = client.post(f"/api/clients/{juniper['id']}/chat", headers=hdr_owner_a, json={"question": "Who supplied invoice NST-441 and what is their GSTIN?"})
    assert q1.status_code == 200
    assert q1.json()["cache_status"] == "MISS"
    assert "05DEMOX0441J1ZX" in q1.json()["assistant_message"]["content"]
    assert len(q1.json()["assistant_message"]["citations"]) >= 1

    q2 = client.post(f"/api/clients/{juniper['id']}/chat", headers=hdr_owner_a, json={"question": "Who supplied invoice NST-441 and what is their GSTIN?"})
    assert q2.status_code == 200
    assert q2.json()["cache_status"] == "HIT"

    # Storage keys exist locally before reset (read server-side keys from DB)
    storage = get_storage_backend()
    with SessionLocal() as db:
        j_storage_key = db.get(Document, j_doc_id).storage_key
        custom_storage_key = db.get(Document, custom_doc_id).storage_key
    assert storage.exists(j_storage_key) is True
    assert storage.exists(custom_storage_key) is True

    # 1. Authorization checks on POST /api/system/reset-demo
    assert client.post("/api/system/reset-demo").status_code == 401
    assert client.post("/api/system/reset-demo", headers=hdr_alice).status_code == 403
    assert client.post("/api/system/reset-demo", headers=hdr_bob).status_code == 403
    assert client.post("/api/system/reset-demo", headers=hdr_client_j).status_code == 403
    assert client.post("/api/system/reset-demo", headers=hdr_custom).status_code == 403

    # Production guard check: ENABLE_DEMO_SEED=false blocks reset in production
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("ENABLE_DEMO_SEED", "false")
    monkeypatch.setenv("SECRET_KEY", "test-secret-key-at-least-32-characters-long")
    from app.core.config import get_settings
    get_settings.cache_clear()
    assert client.post("/api/system/reset-demo", headers=hdr_owner_a).status_code == 403

    # Enable demo mode and execute reset
    monkeypatch.setenv("ENABLE_DEMO_SEED", "true")
    get_settings.cache_clear()
    reset_resp = client.post("/api/system/reset-demo", headers=hdr_owner_a)
    assert reset_resp.status_code == 200, reset_resp.text
    summary = reset_resp.json()
    assert summary["reset"] is True
    assert summary["deleted_counts"]["documents"] == 4  # j_doc + stuck_doc + bad + harbor
    assert summary["deleted_counts"]["document_jobs"] == 4
    assert summary["deleted_counts"]["document_pages"] >= 1
    assert summary["deleted_counts"]["document_chunks"] >= 1
    assert summary["deleted_counts"]["invoices"] >= 1
    assert summary["deleted_counts"]["invoice_line_items"] >= 1
    assert summary["deleted_counts"]["chat_sessions"] == 2
    assert summary["deleted_counts"]["chat_messages"] == 4
    assert summary["deleted_counts"]["citations"] >= 1
    assert summary["storage_errors"] == 0
    assert summary["preserved"]["demo_firms"] == 2
    assert summary["preserved"]["demo_workspaces"] == 4

    # Deleted demo storage object is removed; missing key tolerated; non-demo storage untouched
    assert storage.exists(j_storage_key) is False
    assert storage.exists(custom_storage_key) is True

    # Reset again -> idempotent with zero counts and zero errors
    reset_again = client.post("/api/system/reset-demo", headers=hdr_owner_a)
    assert reset_again.status_code == 200
    assert reset_again.json()["deleted_counts"]["documents"] == 0
    assert reset_again.json()["storage_objects_attempted"] == 0

    # Verify DB state: demo workspaces completely empty of docs/jobs/extracted/chunks/chats; custom firm intact; identity intact
    demo_ws_ids = [w["id"] for w in seeded["workspaces"]]
    with SessionLocal() as db:
        for model in (Document, DocumentJob, DocumentPage, ExtractionWarning, Invoice, InvoiceLineItem, DocumentChunk, ChatSession, ChatMessage, Citation):
            assert db.query(model).filter(model.client_workspace_id.in_(demo_ws_ids)).count() == 0

        # Non-demo custom firm document still exists and READY
        custom_doc = db.get(Document, custom_doc_id)
        assert custom_doc is not None and custom_doc.status == DocumentStatus.READY

        # Seeded firms, workspaces, users, memberships, and workspace assignments preserved
        assert db.query(Firm).filter(Firm.slug.in_(("apex-ledger-llp", "summit-tax-associates"))).count() == 2
        assert db.query(ClientWorkspace).filter(ClientWorkspace.id.in_(demo_ws_ids)).count() == 4
        assert db.query(User).filter(User.email.like("%@practicedesk.example")).count() == 5
        assert db.query(FirmMembership).count() >= 5
        assert db.query(WorkspaceMembership).count() >= 4

    # Demo users can still log in and RBAC boundaries remain strictly enforced
    for email in (
        "owner.a@practicedesk.example",
        "alice.a@practicedesk.example",
        "bob.a@practicedesk.example",
        "client.juniper@practicedesk.example",
        "owner.b@practicedesk.example",
    ):
        assert client.post("/api/auth/login", json={"email": email, "password": "DemoPass123!"}).status_code == 200

    assert client.get(f"/api/clients/{juniper['id']}/documents", headers=hdr_bob).status_code == 403
    assert client.get(f"/api/clients/{meridian['id']}/documents", headers=hdr_bob).status_code == 200
    assert client.get(f"/api/clients/{juniper['id']}/documents", headers=hdr_owner_b).status_code == 403
    assert client.get(f"/api/clients/{meridian['id']}/documents", headers=hdr_client_j).status_code == 403
    assert client.get(f"/api/clients/{juniper['id']}/documents", headers=hdr_client_j).status_code == 200

    # Deleted documents cannot be retrieved via chat or cache
    q_after = client.post(f"/api/clients/{juniper['id']}/chat", headers=hdr_owner_a, json={"question": "Who supplied invoice NST-441 and what is their GSTIN?"})
    assert q_after.status_code == 200
    assert q_after.json()["cache_status"] == "MISS"
    assert q_after.json()["assistant_message"]["content"] == "Not found in the indexed documents."
    assert q_after.json()["assistant_message"]["citations"] == []

    # Verify S3StorageBackend.delete tolerates missing (NoSuchKey / 404) without raising
    s3_mock = S3StorageBackend.__new__(S3StorageBackend)
    s3_mock.bucket = "demo-bucket"
    class _FakeS3Client:
        def delete_object(self, Bucket, Key):
            raise ClientError({"Error": {"Code": "NoSuchKey", "Message": "Not found"}}, "DeleteObject")
    s3_mock.client = _FakeS3Client()
    s3_mock.delete("firms/f1/workspaces/w1/missing.pdf")
