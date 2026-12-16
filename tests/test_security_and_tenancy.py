def _signup(client, email, full_name, practice_name=None, is_solo=False):
    resp = client.post(
        "/api/auth/signup",
        json={
            "email": email,
            "full_name": full_name,
            "password": "Password123!",
            "practice_name": practice_name,
            "is_solo_practice": is_solo,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_solo_accountant_signup_and_two_firm_isolation(test_env):
    client = test_env

    # Solo accountant practice
    solo = _signup(client, "solo@cpa.example", "Solo CPA", is_solo=True)
    assert len(solo["firms"]) == 1
    assert solo["firms"][0]["is_solo_practice"] is True
    assert solo["firms"][0]["role"] == "OWNER"

    # Two independent firms
    seed_resp = client.post("/api/system/seed-demo")
    assert seed_resp.status_code == 200
    seeded = seed_resp.json()
    assert len(seeded["firms"]) == 2
    juniper_ws = next(w for w in seeded["workspaces"] if w["name"] == "Juniper Transit")
    meridian_ws = next(w for w in seeded["workspaces"] if w["name"] == "Meridian Venue Works")
    harbor_ws = next(w for w in seeded["workspaces"] if w["name"] == "Harbor Retail Group")

    # Login as Firm A Owner, Firm A Accountant Bob (Meridian-only), Firm A Client User (Juniper-only), Firm B Owner
    owner_a = client.post("/api/auth/login", json={"email": "owner.a@practicedesk.example", "password": "DemoPass123!"}).json()
    bob_a = client.post("/api/auth/login", json={"email": "bob.a@practicedesk.example", "password": "DemoPass123!"}).json()
    juniper_user = client.post("/api/auth/login", json={"email": "client.juniper@practicedesk.example", "password": "DemoPass123!"}).json()
    owner_b = client.post("/api/auth/login", json={"email": "owner.b@practicedesk.example", "password": "DemoPass123!"}).json()

    # Upload a PDF into Juniper Transit as Firm A Owner
    sample_pdf = b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\ntrailer <<>>\n%%EOF"
    # Use a real minimal valid PDF from PyMuPDF
    import pymupdf as fitz
    doc = fitz.open()
    pg = doc.new_page()
    pg.insert_text((72, 72), "TAX INVOICE\nSUPPLIER: Alpha Timber\nGSTIN sample: 05DEMOALPHA123\nDescription Qty Unit price Amount\nPine planks 2 500.00 1000.00\nSubtotal: 1000.00")
    pdf_bytes = doc.tobytes()
    doc.close()

    up = client.post(
        f"/api/clients/{juniper_ws['id']}/documents",
        headers={"Authorization": f"Bearer {owner_a['access_token']}"},
        files=[("files", ("alpha.pdf", pdf_bytes, "application/pdf"))],
    )
    assert up.status_code == 202, up.text
    juniper_doc_id = up.json()["results"][0]["document"]["id"]

    # 1. Bob (same firm, assigned ONLY to Meridian) -> DENIED on ALL Juniper endpoints (direct URL manipulation blocked)
    bob_hdr = {"Authorization": f"Bearer {bob_a['access_token']}"}
    assert client.get(f"/api/clients/{juniper_ws['id']}", headers=bob_hdr).status_code == 403
    assert client.get(f"/api/clients/{juniper_ws['id']}/documents", headers=bob_hdr).status_code == 403
    assert client.get(f"/api/documents/{juniper_doc_id}", headers=bob_hdr).status_code == 403
    assert client.get(f"/api/documents/{juniper_doc_id}/status", headers=bob_hdr).status_code == 403
    assert client.get(f"/api/documents/{juniper_doc_id}/extraction", headers=bob_hdr).status_code == 403
    assert client.get(f"/api/documents/{juniper_doc_id}/file", headers=bob_hdr).status_code == 403
    assert client.get(f"/api/documents/{juniper_doc_id}/pages/1/image", headers=bob_hdr).status_code == 403
    assert client.get(f"/api/documents/{juniper_doc_id}/export", headers=bob_hdr).status_code == 403
    assert client.post(f"/api/documents/{juniper_doc_id}/retry", headers=bob_hdr).status_code == 403
    assert client.get(f"/api/clients/{juniper_ws['id']}/chat/sessions", headers=bob_hdr).status_code == 403
    assert client.post(f"/api/clients/{juniper_ws['id']}/chat", headers=bob_hdr, json={"question": "Who supplied timber?"}).status_code == 403
    # Bob CAN access Meridian
    assert client.get(f"/api/clients/{meridian_ws['id']}", headers=bob_hdr).status_code == 200

    # 2. Firm B Owner -> DENIED on all Firm A workspaces, documents, images, exports, and chat (direct URL manipulation blocked)
    b_hdr = {"Authorization": f"Bearer {owner_b['access_token']}"}
    assert client.get(f"/api/clients/{juniper_ws['id']}", headers=b_hdr).status_code == 403
    assert client.get(f"/api/clients/{meridian_ws['id']}", headers=b_hdr).status_code == 403
    assert client.get(f"/api/documents/{juniper_doc_id}", headers=b_hdr).status_code == 403
    assert client.get(f"/api/documents/{juniper_doc_id}/status", headers=b_hdr).status_code == 403
    assert client.get(f"/api/documents/{juniper_doc_id}/extraction", headers=b_hdr).status_code == 403
    assert client.get(f"/api/documents/{juniper_doc_id}/file", headers=b_hdr).status_code == 403
    assert client.get(f"/api/documents/{juniper_doc_id}/pages/1/image", headers=b_hdr).status_code == 403
    assert client.get(f"/api/documents/{juniper_doc_id}/export", headers=b_hdr).status_code == 403
    assert client.post(f"/api/documents/{juniper_doc_id}/retry", headers=b_hdr).status_code == 403
    assert client.post(f"/api/clients/{juniper_ws['id']}/chat", headers=b_hdr, json={"question": "Alpha Timber"}).status_code == 403
    # Unauthenticated & tampered tokens must return 401
    assert client.get(f"/api/documents/{juniper_doc_id}/file").status_code == 401
    assert client.get(f"/api/documents/{juniper_doc_id}/file", headers={"Authorization": "Bearer invalid.jwt.token"}).status_code == 401
    # Firm B Owner CAN access Firm B's Harbor workspace
    assert client.get(f"/api/clients/{harbor_ws['id']}", headers=b_hdr).status_code == 200

    # 3. Juniper Client User -> allowed ONLY in Juniper, denied in Meridian
    j_hdr = {"Authorization": f"Bearer {juniper_user['access_token']}"}
    assert client.get(f"/api/clients/{juniper_ws['id']}", headers=j_hdr).status_code == 200
    assert client.get(f"/api/clients/{meridian_ws['id']}", headers=j_hdr).status_code == 403

    # 4. Client-scoped chat isolation: Juniper conversation & evidence CANNOT leak or be reused in Meridian
    from tests.conftest import wait_for_doc_terminal
    wait_for_doc_terminal(client, owner_a["access_token"], juniper_doc_id)

    a_hdr = {"Authorization": f"Bearer {owner_a['access_token']}"}
    j_chat = client.post(
        f"/api/clients/{juniper_ws['id']}/chat",
        headers=a_hdr,
        json={"question": "Who supplied Pine planks in Alpha Timber invoice?"},
    )
    assert j_chat.status_code == 200
    juniper_session_id = j_chat.json()["session_id"]
    assert "Alpha Timber" in j_chat.json()["assistant_message"]["content"]

    # Attempting to pass Juniper session_id into Meridian or read Juniper session via Meridian URL -> 403
    cross_chat = client.post(
        f"/api/clients/{meridian_ws['id']}/chat",
        headers=a_hdr,
        json={"question": "Hello", "session_id": juniper_session_id},
    )
    assert cross_chat.status_code == 403
    assert client.get(f"/api/clients/{meridian_ws['id']}/chat/sessions/{juniper_session_id}", headers=a_hdr).status_code == 403
    assert client.get(f"/api/clients/{juniper_ws['id']}/chat/sessions/{juniper_session_id}", headers=bob_hdr).status_code == 403
    assert client.get(f"/api/clients/{juniper_ws['id']}/chat/sessions/{juniper_session_id}", headers=b_hdr).status_code == 403

    # Fresh chat in Meridian must NOT see Juniper's Alpha Timber doc, messages, or cache
    m_sessions = client.get(f"/api/clients/{meridian_ws['id']}/chat/sessions", headers=a_hdr).json()
    assert all(s["id"] != juniper_session_id for s in m_sessions)
    m_chat = client.post(
        f"/api/clients/{meridian_ws['id']}/chat",
        headers=a_hdr,
        json={"question": "Who supplied Pine planks in Alpha Timber invoice?"},
    )
    assert m_chat.status_code == 200
    assert m_chat.json()["session_id"] != juniper_session_id
    assert m_chat.json()["cache_status"] == "MISS"
    assert m_chat.json()["assistant_message"]["content"] == "Not found in the indexed documents."


def test_demo_seed_safety_and_health_endpoints(test_env, monkeypatch):
    client = test_env
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").json() == {"status": "ready"}

    # In production without ENABLE_DEMO_SEED=true, /api/system/seed-demo must be forbidden (403)
    import app.main as main_mod
    monkeypatch.setattr(main_mod.settings, "APP_ENV", "production")
    monkeypatch.setattr(main_mod.settings, "ENABLE_DEMO_SEED", False)
    r_blocked = client.post("/api/system/seed-demo")
    assert r_blocked.status_code == 403

    # With ENABLE_DEMO_SEED=true, seeding is allowed and idempotent
    monkeypatch.setattr(main_mod.settings, "ENABLE_DEMO_SEED", True)
    r_ok1 = client.post("/api/system/seed-demo")
    r_ok2 = client.post("/api/system/seed-demo")
    assert r_ok1.status_code == 200 and r_ok2.status_code == 200
    assert r_ok1.json()["firms"][0]["id"] == r_ok2.json()["firms"][0]["id"]
