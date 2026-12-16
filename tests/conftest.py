import os
import sys
import time
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

FIXTURES_ROOT = Path(__file__).resolve().parents[2] / "UBI_SDE_Dense_Demo_Fixtures"


@pytest.fixture(scope="function")
def test_env(tmp_path, monkeypatch):
    db_path = tmp_path / "test_practice_desk.db"
    storage_dir = tmp_path / "storage"
    storage_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")
    monkeypatch.setenv("LOCAL_STORAGE_PATH", str(storage_dir))
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("USE_IN_PROCESS_WORKER", "true")
    monkeypatch.setenv("LLM_PROVIDER", "extractive_fallback")
    monkeypatch.setenv("APP_ENV", "testing")
    monkeypatch.setenv("EMBEDDING_BACKEND", "hash")
    monkeypatch.setenv("OCR_ENGINE", "rapidocr")
    monkeypatch.setenv("SECRET_KEY", "test-secret-key-at-least-32-characters-long")

    from app.core.config import get_settings
    from app.core.cache import retrieval_cache
    from app.core.database import Base, reset_engine

    get_settings.cache_clear()
    retrieval_cache.clear_local()
    retrieval_cache.reset_connection()
    eng = reset_engine(f"sqlite:///{db_path}")
    import app.models  # noqa: F401
    Base.metadata.create_all(bind=eng)

    from app.main import app
    with TestClient(app) as client:
        yield client


def wait_for_doc_terminal(client: TestClient, token: str, doc_id: str, timeout: float = 30.0) -> dict:
    headers = {"Authorization": f"Bearer {token}"}
    deadline = time.time() + timeout
    while time.time() < deadline:
        resp = client.get(f"/api/documents/{doc_id}/status", headers=headers)
        assert resp.status_code == 200, resp.text
        data = resp.json()
        if data["document"]["status"] in ("READY", "FAILED"):
            return data
        time.sleep(0.2)
    raise TimeoutError(f"Document {doc_id} did not finish processing within {timeout}s")
