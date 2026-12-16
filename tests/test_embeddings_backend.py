import math
import sys

import pytest
from pydantic import ValidationError


def test_hash_embedding_backend_does_not_import_ml_libs(monkeypatch):
    monkeypatch.setenv("EMBEDDING_BACKEND", "hash")
    monkeypatch.setenv("EMBEDDING_DIM", "384")

    from app.core.config import get_settings
    from app.services.embeddings import embedding_service

    get_settings.cache_clear()
    embedding_service.reset()

    vectors = embedding_service.embed_texts(
        [
            "Cedar Fulfilment temperature-controlled shipment claim within 72 hours",
            "Timber supplier GSTIN 29AABCT1234F1Z5",
        ]
    )
    query_vec = embedding_service.embed_query("temperature-controlled shipment claim deadline")

    assert len(vectors) == 2
    assert len(vectors[0]) == 384
    assert len(query_vec) == 384
    assert embedding_service.backend_label == "deterministic-hash-384"

    norm = math.sqrt(sum(v * v for v in query_vec))
    assert math.isclose(norm, 1.0, rel_tol=1e-5)
    assert "torch" not in sys.modules
    assert "sentence_transformers" not in sys.modules


def test_production_secret_key_length_enforced():
    from app.core.config import Settings

    with pytest.raises(ValidationError, match="at least 32 bytes"):
        Settings(APP_ENV="production", SECRET_KEY="short7")

    ok = Settings(
        APP_ENV="production",
        SECRET_KEY="a-strong-production-secret-key-with-at-least-32-bytes",
    )
    assert ok.APP_ENV == "production"


def test_health_and_ready_do_not_initialize_heavy_models(test_env):
    for mod in ("torch", "sentence_transformers"):
        assert mod not in sys.modules

    for path in ("/health", "/api/health", "/ready", "/api/ready"):
        resp = test_env.get(path)
        assert resp.status_code == 200, resp.text

    assert "torch" not in sys.modules
    assert "sentence_transformers" not in sys.modules
