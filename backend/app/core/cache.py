import hashlib
import json
import logging
import threading
import time
from collections import OrderedDict
from typing import Any, Optional
import redis
from app.core.config import get_settings

logger = logging.getLogger("practice_desk.cache")


def normalize_query(query: str) -> str:
    return " ".join((query or "").strip().lower().split())


def build_retrieval_cache_key(
    firm_id: str,
    workspace_id: str,
    query: str,
    document_id: Optional[str],
    index_version: int,
    retrieval_model_version: str,
) -> str:
    norm = normalize_query(query)
    q_hash = hashlib.sha256(norm.encode("utf-8")).hexdigest()[:24]
    doc_scope = document_id or "all"
    return (
        f"pd:rag:v1:firm={firm_id}:ws={workspace_id}:doc={doc_scope}"
        f":idx={index_version}:model={retrieval_model_version}:q={q_hash}"
    )


class RetrievalCache:
    """Redis-backed query retrieval cache with automatic in-memory LRU+TTL fallback."""

    def __init__(self, max_local_items: int = 512):
        self.max_local_items = max_local_items
        self._local: OrderedDict[str, tuple[float, str]] = OrderedDict()
        self._lock = threading.Lock()
        self._redis_client: Optional[redis.Redis] = None
        self._redis_checked = False
        self._redis_available = False

    def _get_redis(self) -> Optional[redis.Redis]:
        settings = get_settings()
        if not self._redis_checked:
            self._redis_checked = True
            try:
                client = redis.Redis.from_url(
                    settings.REDIS_URL,
                    socket_connect_timeout=0.5,
                    socket_timeout=0.5,
                    decode_responses=True,
                )
                client.ping()
                self._redis_client = client
                self._redis_available = True
            except Exception as exc:
                logger.info("Redis unavailable for cache (%s); using in-memory TTL LRU cache", exc)
                self._redis_client = None
                self._redis_available = False
        return self._redis_client if self._redis_available else None

    def reset_connection(self):
        self._redis_checked = False
        self._redis_available = False
        self._redis_client = None

    @property
    def backend_name(self) -> str:
        return "redis" if self._get_redis() is not None else "in_memory_lru"

    def get_json(self, key: str) -> Optional[dict[str, Any]]:
        client = self._get_redis()
        if client is not None:
            try:
                raw = client.get(key)
                if raw is not None:
                    logger.info("CACHE HIT [redis] key=%s", key)
                    return json.loads(raw)
                logger.info("CACHE MISS [redis] key=%s", key)
                return None
            except Exception as exc:
                logger.warning("Redis cache get failed (%s); falling back to local cache", exc)

        now = time.monotonic()
        with self._lock:
            item = self._local.get(key)
            if item is None:
                logger.info("CACHE MISS [memory] key=%s", key)
                return None
            expires_at, raw = item
            if expires_at < now:
                del self._local[key]
                logger.info("CACHE MISS (expired) [memory] key=%s", key)
                return None
            self._local.move_to_end(key)
            logger.info("CACHE HIT [memory] key=%s", key)
            return json.loads(raw)

    def set_json(self, key: str, value: dict[str, Any], ttl_seconds: Optional[int] = None) -> None:
        ttl = ttl_seconds or get_settings().CACHE_TTL_SECONDS
        raw = json.dumps(value)
        client = self._get_redis()
        if client is not None:
            try:
                client.setex(key, ttl, raw)
                return
            except Exception as exc:
                logger.warning("Redis cache set failed (%s); writing local cache", exc)

        with self._lock:
            self._local[key] = (time.monotonic() + ttl, raw)
            self._local.move_to_end(key)
            while len(self._local) > self.max_local_items:
                self._local.popitem(last=False)

    def clear_local(self):
        with self._lock:
            self._local.clear()

    def invalidate_workspaces(self, workspace_ids: list[str]) -> int:
        """Remove cached RAG entries for the given workspaces from local LRU and Redis."""
        if not workspace_ids:
            return 0
        ws_tokens = [f":ws={ws_id}:" for ws_id in workspace_ids]
        removed = 0
        with self._lock:
            keys_to_del = [k for k in self._local.keys() if any(tok in k for tok in ws_tokens)]
            for k in keys_to_del:
                self._local.pop(k, None)
                removed += 1
        client = self._get_redis()
        if client is not None:
            for ws_id in workspace_ids:
                try:
                    batch = list(client.scan_iter(match=f"pd:rag:v1:*:ws={ws_id}:*", count=200))
                    if batch:
                        removed += int(client.delete(*batch) or 0)
                except Exception as exc:
                    logger.warning("Redis cache invalidation warning for ws=%s: %s", ws_id, exc)
        return removed


retrieval_cache = RetrievalCache()


class FirmConcurrencyLimiter:
    """Noisy-neighbor protection: caps concurrent active extraction jobs per firm."""

    def __init__(self):
        self._lock = threading.Lock()
        self._active_per_firm: dict[str, int] = {}

    def try_acquire(self, firm_id: str, max_concurrent: int) -> bool:
        with self._lock:
            current = self._active_per_firm.get(firm_id, 0)
            if current >= max_concurrent:
                return False
            self._active_per_firm[firm_id] = current + 1
            return True

    def release(self, firm_id: str) -> None:
        with self._lock:
            current = self._active_per_firm.get(firm_id, 0)
            if current <= 1:
                self._active_per_firm.pop(firm_id, None)
            else:
                self._active_per_firm[firm_id] = current - 1

    def active_count(self, firm_id: str) -> int:
        with self._lock:
            return self._active_per_firm.get(firm_id, 0)


firm_limiter = FirmConcurrencyLimiter()
