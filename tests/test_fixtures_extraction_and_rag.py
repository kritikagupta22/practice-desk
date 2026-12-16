from tests.conftest import FIXTURES_ROOT, wait_for_doc_terminal


def _upload_and_wait(client, token, ws_id, path, mime):
    with open(path, "rb") as f:
        data = f.read()
    resp = client.post(
        f"/api/clients/{ws_id}/documents",
        headers={"Authorization": f"Bearer {token}"},
        files=[("files", (path.name, data, mime))],
    )
    assert resp.status_code == 202, resp.text
    doc_id = resp.json()["results"][0]["document"]["id"]
    st = wait_for_doc_terminal(client, token, doc_id, timeout=180.0)
    return doc_id, st


def test_juniper_meridian_cedar_fixtures_and_cache(test_env):
    client = test_env
    seeded = client.post("/api/system/seed-demo").json()
    juniper_ws = next(w for w in seeded["workspaces"] if w["name"] == "Juniper Transit")
    meridian_ws = next(w for w in seeded["workspaces"] if w["name"] == "Meridian Venue Works")
    cedar_ws = next(w for w in seeded["workspaces"] if w["name"] == "Cedar Fulfilment")

    owner_a = client.post("/api/auth/login", json={"email": "owner.a@practicedesk.example", "password": "DemoPass123!"}).json()
    tok = owner_a["access_token"]
    hdr = {"Authorization": f"Bearer {tok}"}

    # --- JUNIPER TRANSIT ---
    j_steel_id, st1 = _upload_and_wait(client, tok, juniper_ws["id"], FIXTURES_ROOT / "01_Juniper_Transit" / "01_steel_tax_invoice.pdf", "application/pdf")
    j_timber_id, st2 = _upload_and_wait(client, tok, juniper_ws["id"], FIXTURES_ROOT / "01_Juniper_Transit" / "02_timber_handwritten_scan.pdf", "application/pdf")
    j_shoes_id, st3 = _upload_and_wait(client, tok, juniper_ws["id"], FIXTURES_ROOT / "01_Juniper_Transit" / "03_safety_footwear_invoice.pdf", "application/pdf")
    assert st1["document"]["status"] == "READY"
    assert st2["document"]["status"] == "READY"
    assert st3["document"]["status"] == "READY"

    # Verify selective OCR: selectable text PDFs did NOT invoke OCR; scanned timber PDF DID invoke OCR
    ext_steel = client.get(f"/api/documents/{j_steel_id}/extraction", headers=hdr).json()
    assert all(p["ocr_invoked"] is False for p in ext_steel["pages"])
    assert len(ext_steel["invoices"]) == 1
    assert ext_steel["invoices"][0]["vendor_name"] == "Northforge Steelworks"
    assert len(ext_steel["invoices"][0]["line_items"]) == 30

    ext_timber = client.get(f"/api/documents/{j_timber_id}/extraction", headers=hdr).json()
    assert all(p["ocr_invoked"] is True for p in ext_timber["pages"])

    # JSON export contract
    exp = client.get(f"/api/documents/{j_steel_id}/export", headers=hdr)
    assert exp.status_code == 200
    assert exp.json()["schema_version"] == "practice-desk.extraction.v1"

    # Juniper required demo questions + cache MISS -> HIT -> invalidation on new READY doc
    q_j1 = client.post(
        f"/api/clients/{juniper_ws['id']}/chat",
        headers=hdr,
        json={"question": "Who supplied our steel stock, timber and safety shoes?"},
    )
    assert q_j1.status_code == 200
    d_j1 = q_j1.json()
    assert d_j1["cache_status"] == "MISS"
    ans_j1 = d_j1["assistant_message"]["content"]
    assert "Northforge Steelworks" in ans_j1
    assert "Dockstep Industrial Footwear" in ans_j1

    # Repeat identical query -> CACHE HIT
    q_j1_repeat = client.post(
        f"/api/clients/{juniper_ws['id']}/chat",
        headers=hdr,
        json={"question": "Who supplied our steel stock, timber and safety shoes?"},
    )
    assert q_j1_repeat.status_code == 200
    assert q_j1_repeat.json()["cache_status"] == "HIT"

    # Upload another READY doc to Juniper -> increments index_version -> invalidates cache -> CACHE MISS
    _upload_and_wait(client, tok, juniper_ws["id"], FIXTURES_ROOT / "04_OCR_And_Recovery" / "01_text_invoice.pdf", "application/pdf")
    q_j1_after = client.post(
        f"/api/clients/{juniper_ws['id']}/chat",
        headers=hdr,
        json={"question": "Who supplied our steel stock, timber and safety shoes?"},
    )
    assert q_j1_after.status_code == 200
    assert q_j1_after.json()["cache_status"] == "MISS"
    assert q_j1_after.json()["index_version"] > d_j1["index_version"]

    # Timber GSTIN question
    q_j2 = client.post(
        f"/api/clients/{juniper_ws['id']}/chat",
        headers=hdr,
        json={"question": "What GSTIN is listed for the timber supplier?"},
    )
    assert q_j2.status_code == 200
    assert len(q_j2.json()["assistant_message"]["citations"]) >= 1

    # --- MERIDIAN VENUE WORKS ---
    m_dist_id, _ = _upload_and_wait(client, tok, meridian_ws["id"], FIXTURES_ROOT / "02_Meridian_Venue_Works" / "01_steel_distributor_invoice.pdf", "application/pdf")
    m_mfg_id, _ = _upload_and_wait(client, tok, meridian_ws["id"], FIXTURES_ROOT / "02_Meridian_Venue_Works" / "03_manufacturer_registration_scan.pdf", "application/pdf")
    m_reg_id, _ = _upload_and_wait(client, tok, meridian_ws["id"], FIXTURES_ROOT / "02_Meridian_Venue_Works" / "04_GST_sectionwise_invoice_register.pdf", "application/pdf")

    # Verify 173-row register extracted scalably with table headers, page transitions & identifiers
    ext_reg = client.get(f"/api/documents/{m_reg_id}/extraction", headers=hdr).json()
    reg_tables = ext_reg["structured_data"]["tables"]
    assert len(reg_tables) == 7
    total_reg_rows = sum(t["row_count"] for t in reg_tables)
    assert total_reg_rows == 173
    expected_headers = ["#", "Section", "Period", "Counterparty", "GSTIN sample", "Place of supply", "Document no.", "Doc date", "Rate", "Taxable INR", "Tax INR", "Gross INR"]
    assert all(t["headers"] == expected_headers for t in reg_tables)
    assert reg_tables[0]["page_number"] == 1 and reg_tables[0]["rows"][0]["Document no."] == "MVW-0514"
    assert reg_tables[1]["page_number"] == 2 and reg_tables[1]["rows"][0]["#"] == "26"
    assert reg_tables[-1]["page_number"] == 7 and reg_tables[-1]["rows"][-1]["#"] == "173"
    assert all(t.get("bbox") is not None for t in reg_tables)

    # Search for a specific register entry inside Meridian RAG
    q_reg = client.post(
        f"/api/clients/{meridian_ws['id']}/chat",
        headers=hdr,
        json={"question": "Which counterparty is listed for invoice MVW-0514 in the GST register?", "document_id": m_reg_id},
    )
    assert q_reg.status_code == 200
    assert "Mallowleaf Events" in q_reg.json()["assistant_message"]["content"]
    assert any(c["document_id"] == m_reg_id and c["page_number"] == 1 for c in q_reg.json()["assistant_message"]["citations"])

    q_m = client.post(
        f"/api/clients/{meridian_ws['id']}/chat",
        headers=hdr,
        json={"question": "Who supplied our steel, who manufactured it, and what GSTIN belongs to the manufacturer?"},
    )
    assert q_m.status_code == 200
    m_ans = q_m.json()["assistant_message"]["content"]
    assert "Rivetlane Metals Distribution" in m_ans
    assert "Arcbeam Rolling Works" in m_ans
    cited_doc_ids = {c["document_id"] for c in q_m.json()["assistant_message"]["citations"]}
    assert m_dist_id in cited_doc_ids
    assert m_mfg_id in cited_doc_ids

    # --- CEDAR FULFILMENT (24-page buried clause + notice vs agreement + no-answer) ---
    c_notice_id, _ = _upload_and_wait(client, tok, cedar_ws["id"], FIXTURES_ROOT / "03_Cedar_Fulfilment" / "01_cold_chain_service_notice.pdf", "application/pdf")
    c_agree_id, _ = _upload_and_wait(client, tok, cedar_ws["id"], FIXTURES_ROOT / "03_Cedar_Fulfilment" / "02_vendor_agreement_24_pages.pdf", "application/pdf")

    q_c1 = client.post(
        f"/api/clients/{cedar_ws['id']}/chat",
        headers=hdr,
        json={"question": "What is the claim deadline for a delayed temperature-controlled shipment? Does the service notice state a different deadline, or does the agreement supply it?"},
    )
    assert q_c1.status_code == 200
    c1_ans = q_c1.json()["assistant_message"]["content"]
    assert "14" in c1_ans and "calendar days" in c1_ans.lower()
    c1_citations = q_c1.json()["assistant_message"]["citations"]
    assert any(c["document_id"] == c_agree_id and c["page_number"] == 13 for c in c1_citations)
    assert any(c["document_id"] == c_notice_id for c in c1_citations)

    # Unsupported question -> honest no-answer
    q_c_none = client.post(
        f"/api/clients/{cedar_ws['id']}/chat",
        headers=hdr,
        json={"question": "What is the Bitcoin wallet address for Bluefen Logistics CEO?"},
    )
    assert q_c_none.status_code == 200
    assert q_c_none.json()["assistant_message"]["content"] == "Not found in the indexed documents."
    assert q_c_none.json()["assistant_message"]["citations"] == []
