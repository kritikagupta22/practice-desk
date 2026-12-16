import pymupdf as fitz
from tests.conftest import FIXTURES_ROOT, wait_for_doc_terminal


def _make_pdf_bytes(text: str) -> bytes:
    doc = fitz.open()
    pg = doc.new_page()
    pg.insert_text((72, 72), text)
    b = doc.tobytes()
    doc.close()
    return b


def test_validation_dedup_corrupt_isolation_and_retries(test_env):
    client = test_env
    seeded = client.post("/api/system/seed-demo").json()
    juniper_ws = next(w for w in seeded["workspaces"] if w["name"] == "Juniper Transit")
    owner_a = client.post("/api/auth/login", json={"email": "owner.a@practicedesk.example", "password": "DemoPass123!"}).json()
    hdr = {"Authorization": f"Bearer {owner_a['access_token']}"}

    # 1. Reject unsupported file content (exe/text disguised as PDF)
    bad = client.post(
        f"/api/clients/{juniper_ws['id']}/documents",
        headers=hdr,
        files=[("files", ("malware.pdf", b"MZ\x90\x00not a pdf", "application/pdf"))],
    )
    assert bad.status_code == 415

    # 2. Upload valid PDF, wait for READY
    pdf1 = _make_pdf_bytes("TAX INVOICE\nSUPPLIER: Vertex Steel\nGSTIN sample: 05DEMOVERTEX1\nDescription Qty Unit price Amount\nSteel rod 5 100.00 500.00\nSubtotal: 500.00")
    up1 = client.post(
        f"/api/clients/{juniper_ws['id']}/documents",
        headers=hdr,
        files=[("files", ("invoice.pdf", pdf1, "application/pdf"))],
    )
    assert up1.status_code == 202
    doc1_id = up1.json()["results"][0]["document"]["id"]
    wait_for_doc_terminal(client, owner_a["access_token"], doc1_id)

    # 3. Upload exact same bytes again -> deduplicated, reused, no duplicate searchable doc
    up_dup = client.post(
        f"/api/clients/{juniper_ws['id']}/documents",
        headers=hdr,
        files=[("files", ("renamed_copy.pdf", pdf1, "application/pdf"))],
    )
    assert up_dup.status_code == 202
    assert up_dup.json()["deduplicated_count"] == 1
    assert up_dup.json()["results"][0]["document"]["id"] == doc1_id

    # 4. Upload SAME filename with DIFFERENT bytes -> new document!
    pdf2 = _make_pdf_bytes("TAX INVOICE\nSUPPLIER: Horizon Timber\nGSTIN sample: 05DEMOHORIZON2\nDescription Qty Unit price Amount\nOak beam 2 300.00 600.00\nSubtotal: 600.00")
    up_diff = client.post(
        f"/api/clients/{juniper_ws['id']}/documents",
        headers=hdr,
        files=[("files", ("invoice.pdf", pdf2, "application/pdf"))],
    )
    assert up_diff.status_code == 202
    assert up_diff.json()["uploaded_count"] == 1
    doc2_id = up_diff.json()["results"][0]["document"]["id"]
    assert doc2_id != doc1_id
    wait_for_doc_terminal(client, owner_a["access_token"], doc2_id)

    # 4b. Identical bytes in ANOTHER workspace (Meridian) must NOT reuse Juniper's doc
    meridian_ws = next(w for w in seeded["workspaces"] if w["name"] == "Meridian Venue Works")
    up_other_ws = client.post(
        f"/api/clients/{meridian_ws['id']}/documents",
        headers=hdr,
        files=[("files", ("invoice.pdf", pdf1, "application/pdf"))],
    )
    assert up_other_ws.status_code == 202
    assert up_other_ws.json()["deduplicated_count"] == 0
    assert up_other_ws.json()["results"][0]["document"]["id"] != doc1_id
    wait_for_doc_terminal(client, owner_a["access_token"], up_other_ws.json()["results"][0]["document"]["id"])

    # Verify doc-filter cache isolation in Juniper
    f_q1 = client.post(
        f"/api/clients/{juniper_ws['id']}/chat",
        headers=hdr,
        json={"question": "Who supplied steel or oak?", "document_id": doc1_id},
    ).json()
    f_q2 = client.post(
        f"/api/clients/{juniper_ws['id']}/chat",
        headers=hdr,
        json={"question": "Who supplied steel or oak?", "document_id": doc2_id},
    ).json()
    assert f_q1["cache_status"] == "MISS" and f_q2["cache_status"] == "MISS"
    assert f_q1["assistant_message"]["content"] != f_q2["assistant_message"]["content"]

    # 5. Corrupted PDF fails cleanly at EXTRACTING without blocking workspace
    corrupt_bytes = (FIXTURES_ROOT / "04_OCR_And_Recovery" / "corrupted_invoice_expected_failure.pdf").read_bytes()
    up_corrupt = client.post(
        f"/api/clients/{juniper_ws['id']}/documents",
        headers=hdr,
        files=[("files", ("corrupted_invoice_expected_failure.pdf", corrupt_bytes, "application/pdf"))],
    )
    assert up_corrupt.status_code == 202
    corrupt_id = up_corrupt.json()["results"][0]["document"]["id"]
    corrupt_status = wait_for_doc_terminal(client, owner_a["access_token"], corrupt_id)
    assert corrupt_status["document"]["status"] == "FAILED"
    assert corrupt_status["document"]["detailed_stage"] == "FAILED_EXTRACTION"

    # Existing READY docs remain searchable even with a FAILED doc in workspace
    chat = client.post(
        f"/api/clients/{juniper_ws['id']}/chat",
        headers=hdr,
        json={"question": "Who supplied Horizon Timber or Vertex Steel?"},
    )
    assert chat.status_code == 200
    assert "Vertex Steel" in chat.json()["assistant_message"]["content"] or "Horizon Timber" in chat.json()["assistant_message"]["content"]

    # 6. Simulated transient failure on INDEXING (after EXTRACTING wrote pages/invoices) recovers on retry
    pdf3 = _make_pdf_bytes("TAX INVOICE\nSUPPLIER: Copperline Safety\nGSTIN sample: 05DEMOCOPPER3\nDescription Qty Unit price Amount\nHelmet 4 250.00 1000.00\nSubtotal: 1000.00")
    up_retry = client.post(
        f"/api/clients/{juniper_ws['id']}/documents",
        headers=hdr,
        data={"simulate_transient_failures": "2", "simulate_stage": "INDEXING"},
        files=[("files", ("transient_test.pdf", pdf3, "application/pdf"))],
    )
    assert up_retry.status_code == 202
    retry_doc_id = up_retry.json()["results"][0]["document"]["id"]
    retry_status = wait_for_doc_terminal(client, owner_a["access_token"], retry_doc_id, timeout=30.0)
    assert retry_status["document"]["status"] == "READY"
    assert retry_status["latest_job"]["retry_count"] == 2
    assert len(retry_status["latest_job"]["attempt_history_json"]) == 3

    # Verify idempotent retry did NOT create duplicate pages, line items, warnings, or chunks
    ext_res = client.get(f"/api/documents/{retry_doc_id}/extraction", headers=hdr).json()
    assert len(ext_res["pages"]) == 1
    assert len(ext_res["invoices"]) == 1
    assert len(ext_res["invoices"][0]["line_items"]) == 1
    from app.core import database as db_mod
    from app.models.documents import DocumentChunk
    with db_mod.SessionLocal() as db:
        chunk_cnt = db.query(DocumentChunk).filter(DocumentChunk.document_id == retry_doc_id).count()
        assert chunk_cnt >= 1 and chunk_cnt <= 3

    # Manual retry on already READY doc remains idempotent
    r_man = client.post(f"/api/documents/{retry_doc_id}/retry", headers=hdr, json={})
    assert r_man.status_code == 202
    wait_for_doc_terminal(client, owner_a["access_token"], retry_doc_id, timeout=30.0)
    ext_after = client.get(f"/api/documents/{retry_doc_id}/extraction", headers=hdr).json()
    assert len(ext_after["pages"]) == 1
    assert len(ext_after["invoices"]) == 1
    with db_mod.SessionLocal() as db:
        assert db.query(DocumentChunk).filter(DocumentChunk.document_id == retry_doc_id).count() == chunk_cnt

    # 7. Exhausting max_retries (4 > 3) transitions cleanly to FAILED_INDEXING without infinite loop
    pdf4 = _make_pdf_bytes("TAX INVOICE\nSUPPLIER: Exhaust Test\nSubtotal: 100.00")
    up_exhaust = client.post(
        f"/api/clients/{juniper_ws['id']}/documents",
        headers=hdr,
        data={"simulate_transient_failures": "4", "simulate_stage": "INDEXING"},
        files=[("files", ("exhaust_test.pdf", pdf4, "application/pdf"))],
    )
    exhaust_id = up_exhaust.json()["results"][0]["document"]["id"]
    exhaust_status = wait_for_doc_terminal(client, owner_a["access_token"], exhaust_id, timeout=30.0)
    assert exhaust_status["document"]["status"] == "FAILED"
    assert exhaust_status["document"]["detailed_stage"] == "FAILED_INDEXING"
    assert exhaust_status["latest_job"]["retry_count"] == 3


def test_ready_only_retrieval_excludes_processing_docs(test_env):
    client = test_env
    seeded = client.post("/api/system/seed-demo").json()
    juniper_ws = next(w for w in seeded["workspaces"] if w["name"] == "Juniper Transit")
    owner_a = client.post("/api/auth/login", json={"email": "owner.a@practicedesk.example", "password": "DemoPass123!"}).json()
    hdr = {"Authorization": f"Bearer {owner_a['access_token']}"}

    # Insert a READY doc and a PROCESSING doc directly via DB to test READY-only retrieval strictly
    from app.core import database as db_mod
    from app.models.auth import ClientWorkspace
    from app.models.documents import Document, DocumentChunk, DocumentStatus, ProcessingStage
    with db_mod.SessionLocal() as db:
        ready_doc = Document(
            firm_id=juniper_ws["firm_id"],
            client_workspace_id=juniper_ws["id"],
            uploaded_by_user_id=owner_a["user"]["id"],
            original_filename="ready_invoice.pdf",
            safe_filename="ready_invoice.pdf",
            storage_key="k1",
            mime_type="application/pdf",
            file_size_bytes=100,
            sha256="a" * 64,
            status=DocumentStatus.READY,
            detailed_stage=ProcessingStage.READY,
        )
        proc_doc = Document(
            firm_id=juniper_ws["firm_id"],
            client_workspace_id=juniper_ws["id"],
            uploaded_by_user_id=owner_a["user"]["id"],
            original_filename="processing_invoice.pdf",
            safe_filename="processing_invoice.pdf",
            storage_key="k2",
            mime_type="application/pdf",
            file_size_bytes=100,
            sha256="b" * 64,
            status=DocumentStatus.PROCESSING,
            detailed_stage=ProcessingStage.INDEXING,
        )
        db.add_all([ready_doc, proc_doc])
        db.flush()
        db.add(
            DocumentChunk(
                document_id=ready_doc.id,
                firm_id=juniper_ws["firm_id"],
                client_workspace_id=juniper_ws["id"],
                page_number=1,
                chunk_index=0,
                content="Ready Vendor: Oakridge Logistics supplied pallets",
                token_count=7,
            )
        )
        db.add(
            DocumentChunk(
                document_id=proc_doc.id,
                firm_id=juniper_ws["firm_id"],
                client_workspace_id=juniper_ws["id"],
                page_number=1,
                chunk_index=0,
                content="Secret Processing Vendor: Unindexed Stealth Corp supplied titanium",
                token_count=9,
            )
        )
        db.commit()

    # Querying READY doc succeeds
    r1 = client.post(
        f"/api/clients/{juniper_ws['id']}/chat",
        headers=hdr,
        json={"question": "Who supplied pallets for Oakridge Logistics?"},
    )
    assert r1.status_code == 200
    assert "Oakridge Logistics" in r1.json()["assistant_message"]["content"]

    # Querying PROCESSING doc returns Not found in the indexed documents.
    r2 = client.post(
        f"/api/clients/{juniper_ws['id']}/chat",
        headers=hdr,
        json={"question": "Who supplied titanium for Stealth Corp?"},
    )
    assert r2.status_code == 200
    assert r2.json()["assistant_message"]["content"] == "Not found in the indexed documents."

    # Now transition proc_doc -> READY and bump index_version: repeat question becomes discoverable!
    with db_mod.SessionLocal() as db:
        d = db.get(Document, proc_doc.id)
        d.status = DocumentStatus.READY
        d.detailed_stage = ProcessingStage.READY
        ws = db.get(ClientWorkspace, juniper_ws["id"])
        ws.index_version += 1
        db.commit()

    r3 = client.post(
        f"/api/clients/{juniper_ws['id']}/chat",
        headers=hdr,
        json={"question": "Who supplied titanium for Stealth Corp?"},
    )
    assert r3.status_code == 200
    assert r3.json()["cache_status"] == "MISS"
    assert "Stealth Corp" in r3.json()["assistant_message"]["content"]
