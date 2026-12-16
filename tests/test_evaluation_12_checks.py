import json
import pymupdf as fitz
from tests.conftest import FIXTURES_ROOT, wait_for_doc_terminal


def _upload_wait(client, token, ws_id, path, mime, extra_data=None):
    data = path.read_bytes()
    resp = client.post(
        f"/api/clients/{ws_id}/documents",
        headers={"Authorization": f"Bearer {token}"},
        data=extra_data or {},
        files=[("files", (path.name, data, mime))],
    )
    assert resp.status_code == 202, resp.text
    res = resp.json()["results"][0]
    if res["deduplicated"]:
        return res, None
    st = wait_for_doc_terminal(client, token, res["document"]["id"], timeout=180.0)
    return res, st


def test_12_evaluation_checks_and_record_observations(test_env):
    client = test_env
    seeded = client.post("/api/system/seed-demo").json()
    juniper = next(w for w in seeded["workspaces"] if w["name"] == "Juniper Transit")
    meridian = next(w for w in seeded["workspaces"] if w["name"] == "Meridian Venue Works")
    cedar = next(w for w in seeded["workspaces"] if w["name"] == "Cedar Fulfilment")
    harbor = next(w for w in seeded["workspaces"] if w["name"] == "Harbor Retail Group")

    owner_a = client.post("/api/auth/login", json={"email": "owner.a@practicedesk.example", "password": "DemoPass123!"}).json()
    bob_a = client.post("/api/auth/login", json={"email": "bob.a@practicedesk.example", "password": "DemoPass123!"}).json()
    owner_b = client.post("/api/auth/login", json={"email": "owner.b@practicedesk.example", "password": "DemoPass123!"}).json()

    tok_a = owner_a["access_token"]
    hdr_a = {"Authorization": f"Bearer {tok_a}"}
    hdr_bob = {"Authorization": f"Bearer {bob_a['access_token']}"}
    hdr_b = {"Authorization": f"Bearer {owner_b['access_token']}"}

    observations = {}

    # 1. Selectable-text invoice extraction (no unnecessary OCR + null vs 0 preservation)
    r1, st1 = _upload_wait(client, tok_a, juniper["id"], FIXTURES_ROOT / "01_Juniper_Transit" / "01_steel_tax_invoice.pdf", "application/pdf")
    ext1 = client.get(f"/api/documents/{r1['document']['id']}/extraction", headers=hdr_a).json()
    assert all(p["ocr_invoked"] is False for p in ext1["pages"])
    assert len(ext1["invoices"][0]["line_items"]) == 30
    observations["check_1_selectable_invoice"] = {
        "vendor": ext1["invoices"][0]["vendor_name"],
        "invoice_number": ext1["invoices"][0]["invoice_number"],
        "ocr_invoked_pages": [p["ocr_invoked"] for p in ext1["pages"]],
        "line_items": len(ext1["invoices"][0]["line_items"]),
        "displayed_total": ext1["invoices"][0]["displayed_total"],
        "calculated_line_total": ext1["invoices"][0]["calculated_line_total"],
    }

    # Check null vs 0 preservation on synthetic invoice with missing qty vs explicit 0
    doc_null_zero = fitz.open()
    pg = doc_null_zero.new_page()
    pg.insert_text((72, 72), "TAX INVOICE\nSUPPLIER: NullZero Co\nDescription Qty Unit price Amount\nService Fee - 500.00 500.00\nFree Sample 0 100.00 0.00\nSubtotal: 500.00")
    nz_bytes = doc_null_zero.tobytes()
    doc_null_zero.close()
    nz_up = client.post(
        f"/api/clients/{juniper['id']}/documents",
        headers=hdr_a,
        files=[("files", ("null_zero.pdf", nz_bytes, "application/pdf"))],
    ).json()
    wait_for_doc_terminal(client, tok_a, nz_up["results"][0]["document"]["id"])
    nz_ext = client.get(f"/api/documents/{nz_up['results'][0]['document']['id']}/extraction", headers=hdr_a).json()
    items_nz = nz_ext["invoices"][0]["line_items"]
    assert items_nz[0]["quantity"] is None
    assert items_nz[1]["quantity"] == 0.0
    observations["null_vs_zero"] = {"row0_qty": items_nz[0]["quantity"], "row1_qty": items_nz[1]["quantity"]}

    # 2. Scanned invoice / rotated image OCR
    r2, _ = _upload_wait(client, tok_a, juniper["id"], FIXTURES_ROOT / "04_OCR_And_Recovery" / "03_scanned_invoice.png", "image/png")
    ext2 = client.get(f"/api/documents/{r2['document']['id']}/extraction", headers=hdr_a).json()
    assert ext2["pages"][0]["ocr_invoked"] is True
    r2_rot, _ = _upload_wait(client, tok_a, juniper["id"], FIXTURES_ROOT / "04_OCR_And_Recovery" / "timber_invoice_handwritten_rotated.jpg", "image/jpeg")
    ext2_rot = client.get(f"/api/documents/{r2_rot['document']['id']}/extraction", headers=hdr_a).json()
    assert ext2_rot["pages"][0]["ocr_invoked"] is True
    assert ext2_rot["pages"][0]["rotation_applied"] in (90, 180, 270)
    observations["check_2_scanned_ocr"] = {
        "png_engine": ext2["pages"][0]["ocr_engine"],
        "png_conf": ext2["pages"][0]["ocr_confidence"],
        "rotated_jpg_rotation_applied": ext2_rot["pages"][0]["rotation_applied"],
        "rotated_jpg_conf": ext2_rot["pages"][0]["ocr_confidence"],
    }

    # 3. Handwritten / mixed packet & mismatch warning handling
    r3, _ = _upload_wait(client, tok_a, cedar["id"], FIXTURES_ROOT / "03_Cedar_Fulfilment" / "03_mixed_packet_handwritten_receiving_log.pdf", "application/pdf")
    ext3 = client.get(f"/api/documents/{r3['document']['id']}/extraction", headers=hdr_a).json()
    assert ext3["pages"][0]["ocr_invoked"] is False
    assert ext3["pages"][1]["ocr_invoked"] is True
    r3_timb, _ = _upload_wait(client, tok_a, juniper["id"], FIXTURES_ROOT / "01_Juniper_Transit" / "02_timber_handwritten_scan.pdf", "application/pdf")
    ext3_timb = client.get(f"/api/documents/{r3_timb['document']['id']}/extraction", headers=hdr_a).json()
    assert len(ext3_timb["warnings"]) >= 1
    assert len(ext3_timb["invoices"][0]["line_items"]) == 24
    assert ext3_timb["invoices"][0]["calculated_line_total"] == 232036.0
    assert ext3_timb["invoices"][0]["displayed_total"] == 273877.48
    observations["check_3_handwritten_mixed"] = {
        "mixed_packet_ocr_flags": [p["ocr_invoked"] for p in ext3["pages"]],
        "mixed_packet_p2_conf": ext3["pages"][1]["ocr_confidence"],
        "mixed_packet_warnings": [w["warning_type"] for w in ext3["warnings"]],
        "timber_scan_line_items": len(ext3_timb["invoices"][0]["line_items"]),
        "timber_scan_calc_sum": ext3_timb["invoices"][0]["calculated_line_total"],
        "timber_scan_displayed_total": ext3_timb["invoices"][0]["displayed_total"],
        "timber_scan_warnings": [w["message"] for w in ext3_timb["warnings"]],
    }

    # 4 & 5. Long 24-page agreement buried-clause retrieval + unsupported no-answer
    r4_n, _ = _upload_wait(client, tok_a, cedar["id"], FIXTURES_ROOT / "03_Cedar_Fulfilment" / "01_cold_chain_service_notice.pdf", "application/pdf")
    r4_a, _ = _upload_wait(client, tok_a, cedar["id"], FIXTURES_ROOT / "03_Cedar_Fulfilment" / "02_vendor_agreement_24_pages.pdf", "application/pdf")
    q_buried = client.post(
        f"/api/clients/{cedar['id']}/chat",
        headers=hdr_a,
        json={"question": "What is the claim deadline for a delayed temperature-controlled shipment? Does the service notice state a different deadline, or does the agreement supply it?"},
    ).json()
    assert "14" in q_buried["assistant_message"]["content"]
    assert any(c["page_number"] == 13 for c in q_buried["assistant_message"]["citations"])

    q_unsup = client.post(
        f"/api/clients/{cedar['id']}/chat",
        headers=hdr_a,
        json={"question": "What is the offshore Cayman bank IBAN for Bluefen Logistics?"},
    ).json()
    assert q_unsup["assistant_message"]["content"] == "Not found in the indexed documents."
    observations["check_4_buried_clause"] = {
        "cited_pages": [(c["document_name"], c["page_number"], c["section_heading"]) for c in q_buried["assistant_message"]["citations"]],
        "answer_preview": q_buried["assistant_message"]["content"][:220],
    }
    observations["check_5_unsupported"] = q_unsup["assistant_message"]["content"]

    # 6. Duplicate upload (exact bytes)
    r6_dup, _ = _upload_wait(client, tok_a, juniper["id"], FIXTURES_ROOT / "01_Juniper_Transit" / "01_steel_tax_invoice.pdf", "application/pdf")
    assert r6_dup["deduplicated"] is True
    assert r6_dup["document"]["id"] == r1["document"]["id"]
    observations["check_6_duplicate"] = {"deduplicated": r6_dup["deduplicated"], "reused_id": r6_dup["document"]["id"]}

    # 7. Damaged PDF isolation
    r7, st7 = _upload_wait(client, tok_a, juniper["id"], FIXTURES_ROOT / "04_OCR_And_Recovery" / "corrupted_invoice_expected_failure.pdf", "application/pdf")
    assert st7["document"]["status"] == "FAILED"
    assert st7["document"]["detailed_stage"] == "FAILED_EXTRACTION"
    observations["check_7_damaged_pdf"] = {
        "status": st7["document"]["status"],
        "detailed_stage": st7["document"]["detailed_stage"],
        "error_code": st7["document"]["error_code"],
    }

    # Health & readiness endpoints (lightweight, secret-free)
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").json() == {"status": "ready"}

    # 8. Transient retry recovery (using Meridian-owned fixture)
    r8, st8 = _upload_wait(
        client,
        tok_a,
        meridian["id"],
        FIXTURES_ROOT / "02_Meridian_Venue_Works" / "01_steel_distributor_invoice.pdf",
        "application/pdf",
        extra_data={"simulate_transient_failures": "2", "simulate_stage": "EXTRACTING"},
    )
    assert st8["document"]["status"] == "READY"
    assert st8["latest_job"]["retry_count"] == 2
    observations["check_8_transient_retry"] = {
        "final_status": st8["document"]["status"],
        "retry_count": st8["latest_job"]["retry_count"],
        "attempts": len(st8["latest_job"]["attempt_history_json"]),
    }

    # 9 & 10. Repeat-query cache reuse (MISS -> HIT) & invalidation after new READY doc (Meridian-only query)
    meridian_q = "Who supplied steel to Meridian Venue Works?"
    q_c1 = client.post(f"/api/clients/{meridian['id']}/chat", headers=hdr_a, json={"question": meridian_q}).json()
    q_c2 = client.post(f"/api/clients/{meridian['id']}/chat", headers=hdr_a, json={"question": meridian_q}).json()
    assert q_c1["cache_status"] == "MISS"
    assert q_c2["cache_status"] == "HIT"
    assert "Rivetlane Metals Distribution" in q_c1["assistant_message"]["content"]
    _upload_wait(client, tok_a, meridian["id"], FIXTURES_ROOT / "02_Meridian_Venue_Works" / "02_credit_note_with_original_reference.pdf", "application/pdf")
    q_c3 = client.post(f"/api/clients/{meridian['id']}/chat", headers=hdr_a, json={"question": meridian_q}).json()
    assert q_c3["cache_status"] == "MISS"
    assert q_c3["index_version"] > q_c1["index_version"]
    observations["check_9_10_cache"] = {
        "first": q_c1["cache_status"],
        "repeat": q_c2["cache_status"],
        "after_new_ready_doc": q_c3["cache_status"],
        "index_version_before": q_c1["index_version"],
        "index_version_after": q_c3["index_version"],
    }

    # 11 & 12. Cross-client isolation (Bob unassigned to Juniper) & Cross-firm isolation (Firm B Owner)
    cross_client = client.get(f"/api/clients/{juniper['id']}/documents", headers=hdr_bob)
    cross_firm = client.get(f"/api/documents/{r1['document']['id']}/file", headers=hdr_b)
    assert cross_client.status_code == 403
    assert cross_firm.status_code == 403
    observations["check_11_cross_client_status"] = cross_client.status_code
    observations["check_12_cross_firm_status"] = cross_firm.status_code

    print("EVALUATION_OBSERVATIONS=" + json.dumps(observations, indent=2))
