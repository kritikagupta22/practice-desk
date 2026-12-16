import hashlib
import logging
import math
import re
import threading
from typing import Sequence
import numpy as np
from app.core.config import get_settings

logger = logging.getLogger("practice_desk.embeddings")


class EmbeddingStageError(Exception):
    def __init__(self, message: str, transient: bool = True):
        super().__init__(message)
        self.message = message
        self.transient = transient


class EmbeddingService:
    def __init__(self):
        self._st_model = None
        self._loaded_backend: str | None = None
        self._backend_label = "uninitialized"
        self._lock = threading.Lock()

    def reset(self):
        with self._lock:
            self._st_model = None
            self._loaded_backend = None
            self._backend_label = "uninitialized"

    def _ensure_model(self):
        settings = get_settings()
        requested = (settings.EMBEDDING_BACKEND or "hash").strip().lower()
        if self._loaded_backend == requested:
            return
        with self._lock:
            if self._loaded_backend == requested:
                return
            if requested == "hash":
                self._st_model = None
                self._backend_label = "deterministic-hash-384"
                self._loaded_backend = requested
                return

            if requested == "sentence_transformers":
                try:
                    from sentence_transformers import SentenceTransformer
                    self._st_model = SentenceTransformer(settings.EMBEDDING_MODEL_NAME)
                    self._backend_label = f"sentence-transformers/{settings.EMBEDDING_MODEL_NAME}"
                    logger.info("Loaded embedding model %s", self._backend_label)
                except Exception as exc:
                    logger.warning(
                        "Could not load SentenceTransformer (%s); using deterministic 384-dim hash projection",
                        exc,
                    )
                    self._st_model = None
                    self._backend_label = "deterministic-hash-384"
                self._loaded_backend = requested
                return

            raise EmbeddingStageError(
                f"Unsupported EMBEDDING_BACKEND '{settings.EMBEDDING_BACKEND}'. Use 'hash' or 'sentence_transformers'.",
                transient=False,
            )

    @property
    def backend_label(self) -> str:
        self._ensure_model()
        return self._backend_label

    def _hash_embed(self, text: str, dim: int = 384) -> list[float]:
        vec = np.zeros(dim, dtype=np.float32)
        tokens = re.findall(r"[a-z0-9]+", text.lower())
        if not tokens:
            return vec.tolist()
        # Unigrams + bigrams + char 4-grams for semantic/lexical resilience
        features = list(tokens)
        features.extend(f"{tokens[i]}_{tokens[i+1]}" for i in range(len(tokens) - 1))
        for tok in tokens:
            if len(tok) >= 4:
                features.extend(tok[j : j + 4] for j in range(len(tok) - 3))
        for feat in features:
            digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
            idx = int.from_bytes(digest[:4], "little") % dim
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[idx] += sign
        norm = float(np.linalg.norm(vec))
        if norm > 0:
            vec /= norm
        return [round(float(x), 6) for x in vec]

    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        self._ensure_model()
        settings = get_settings()
        if self._st_model is not None:
            embs = self._st_model.encode(
                list(texts),
                normalize_embeddings=True,
                show_progress_bar=False,
            )
            return [[round(float(x), 6) for x in row] for row in embs]
        return [self._hash_embed(t, dim=settings.EMBEDDING_DIM) for t in texts]

    def embed_query(self, query: str) -> list[float]:
        return self.embed_texts([query])[0]


embedding_service = EmbeddingService()


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)
