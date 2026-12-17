import subprocess
import sys
import types
from PIL import Image

from tests.conftest import FIXTURES_ROOT, wait_for_doc_terminal


def test_ocr_engine_rapidocr_never_calls_pytesseract_or_subprocess(monkeypatch):
    monkeypatch.setenv("OCR_ENGINE", "rapidocr")
    from app.core.config import get_settings
    from app.services import extraction as ex

    get_settings.cache_clear()

    def _forbid(*args, **kwargs):
        raise AssertionError("pytesseract / Tesseract subprocess must NOT be invoked when OCR_ENGINE=rapidocr")

    fake_pt = types.ModuleType("pytesseract")
    fake_pt.Output = types.SimpleNamespace(DICT="dict")
    fake_pt.pytesseract = types.SimpleNamespace(tesseract_cmd="tesseract")
    fake_pt.image_to_data = _forbid
    monkeypatch.setitem(sys.modules, "pytesseract", fake_pt)
    monkeypatch.setattr(subprocess, "Popen", _forbid)
    monkeypatch.setattr(subprocess, "run", _forbid)
    monkeypatch.setattr(ex, "_find_tesseract_cmd", lambda: "/usr/bin/tesseract")
    monkeypatch.setattr(
        ex,
        "_get_rapidocr",
        lambda: (lambda arr: ([[[[10, 10], [200, 10], [200, 30], [10, 30]], "ARCBEAM ROLLING WORKS 05DEMOX0105A1ZX", 0.99]], None)),
    )

    img = Image.new("RGB", (400, 500), color="white")
    txt, blocks, conf, engine, rot, _ = ex._run_ocr_with_orientation(img)
    assert engine == "rapidocr"
    assert "ARCBEAM ROLLING WORKS" in txt
    assert conf > 0.9


def test_ocr_engine_rapidocr_failure_does_not_fallback_to_tesseract(monkeypatch):
    monkeypatch.setenv("OCR_ENGINE", "rapidocr")
    from app.core.config import get_settings
    from app.services import extraction as ex

    get_settings.cache_clear()
    monkeypatch.setattr(ex, "_find_tesseract_cmd", lambda: "/usr/bin/tesseract")

    def _broken_ocr():
        def _run(_arr):
            raise RuntimeError("ONNX inference crashed")
        return _run

    monkeypatch.setattr(ex, "_get_rapidocr", _broken_ocr)
    img = Image.new("RGB", (300, 400), color="white")

    try:
        ex._run_ocr_single_orientation(img)
        raise AssertionError("Expected ExtractionStageError")
    except ex.ExtractionStageError as err:
        assert err.code == "OCR_ENGINE_FAILED"
        assert err.transient is True
        assert "RapidOCR" in err.message


def test_ocr_engine_tesseract_mode_and_auto_mode(monkeypatch):
    from app.core.config import get_settings
    from app.services import extraction as ex

    # Explicit tesseract mode fails cleanly when binary missing (no silent RapidOCR fallback)
    monkeypatch.setenv("OCR_ENGINE", "tesseract")
    get_settings.cache_clear()
    monkeypatch.setattr(ex, "_find_tesseract_cmd", lambda: None)
    try:
        ex._resolve_ocr_engine()
        raise AssertionError("Expected OCR_ENGINE_UNAVAILABLE")
    except ex.ExtractionStageError as err:
        assert err.code == "OCR_ENGINE_UNAVAILABLE"

    # Explicit tesseract mode selects tesseract when binary present
    monkeypatch.setattr(ex, "_find_tesseract_cmd", lambda: "/usr/bin/tesseract")
    eng, cmd = ex._resolve_ocr_engine()
    assert eng == "tesseract"
    assert cmd == "/usr/bin/tesseract"

    # Auto mode uses tesseract if available, rapidocr otherwise
    monkeypatch.setenv("OCR_ENGINE", "auto")
    get_settings.cache_clear()
    eng, _ = ex._resolve_ocr_engine()
    assert eng == "tesseract"

    monkeypatch.setattr(ex, "_find_tesseract_cmd", lambda: None)
    eng, cmd = ex._resolve_ocr_engine()
    assert eng == "rapidocr"
    assert cmd is None


def test_meridian_manufacturer_scan_rapidocr_end_to_end_with_credit_note_and_corrupt_isolation(test_env, monkeypatch):
    monkeypatch.setenv("OCR_ENGINE", "rapidocr")
    from app.core.config import get_settings

    get_settings.cache_clear()

    client = test_env
    seeded = client.post("/api/system/seed-demo").json()
    meridian = next(w for w in seeded["workspaces"] if w["name"] == "Meridian Venue Works")
    owner_a = client.post("/api/auth/login", json={"email": "owner.a@practicedesk.example", "password": "DemoPass123!"}).json()
    hdr = {"Authorization": f"Bearer {owner_a['access_token']}"}

    def _upload(path, mime="application/pdf"):
        resp = client.post(
            f"/api/clients/{meridian['id']}/documents",
            headers=hdr,
            files=[("files", (path.name, path.read_bytes(), mime))],
        )
        assert resp.status_code == 202, resp.text
        doc_id = resp.json()["results"][0]["document"]["id"]
        st = wait_for_doc_terminal(client, owner_a["access_token"], doc_id, timeout=180.0)
        return doc_id, st

    dist_id, st_dist = _upload(FIXTURES_ROOT / "02_Meridian_Venue_Works" / "01_steel_distributor_invoice.pdf")
    cn_id, st_cn = _upload(FIXTURES_ROOT / "02_Meridian_Venue_Works" / "02_credit_note_with_original_reference.pdf")
    mfg_id, st_mfg = _upload(FIXTURES_ROOT / "02_Meridian_Venue_Works" / "03_manufacturer_registration_scan.pdf")
    reg_id, st_reg = _upload(FIXTURES_ROOT / "02_Meridian_Venue_Works" / "04_GST_sectionwise_invoice_register.pdf")
    bad_id, st_bad = _upload(FIXTURES_ROOT / "04_OCR_And_Recovery" / "corrupted_invoice_expected_failure.pdf")

    assert st_dist["document"]["status"] == "READY"
    assert st_cn["document"]["status"] == "READY"
    assert st_mfg["document"]["status"] == "READY"
    assert st_reg["document"]["status"] == "READY"
    assert st_bad["document"]["status"] == "FAILED"
    assert st_bad["document"]["failure_stage"] == "EXTRACTING"

    ext_dist = client.get(f"/api/documents/{dist_id}/extraction", headers=hdr).json()
    assert all(p["ocr_invoked"] is False for p in ext_dist["pages"])

    ext_mfg = client.get(f"/api/documents/{mfg_id}/extraction", headers=hdr).json()
    assert ext_mfg["pages"][0]["ocr_invoked"] is True
    assert ext_mfg["pages"][0]["ocr_engine"] == "rapidocr"
    assert "Arcbeam Rolling Works" in ext_mfg["pages"][0]["normalized_text"]
    assert "05DEMOX0105A1ZX" in ext_mfg["pages"][0]["normalized_text"]

    chat = client.post(
        f"/api/clients/{meridian['id']}/chat",
        headers=hdr,
        json={"question": "Who supplied our steel, who manufactured it, and what GSTIN belongs to the manufacturer?"},
    )
    assert chat.status_code == 200, chat.text
    ans = chat.json()["assistant_message"]["content"]
    cites = chat.json()["assistant_message"]["citations"]
    cited_ids = {c["document_id"] for c in cites}

    assert "Rivetlane Metals Distribution" in ans
    assert "Arcbeam Rolling Works" in ans
    assert "05DEMOX0105A1ZX" in ans
    assert dist_id in cited_ids
    assert mfg_id in cited_ids
