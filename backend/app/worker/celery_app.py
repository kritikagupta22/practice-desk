import ssl
from celery import Celery
from app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "practice_desk",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
    include=["app.worker.tasks"],
)

conf_updates = {
    "task_serializer": "json",
    "accept_content": ["json"],
    "result_serializer": "json",
    "timezone": "UTC",
    "enable_utc": True,
    "task_acks_late": True,
    "worker_prefetch_multiplier": 1,
    "task_track_started": True,
    "broker_connection_retry_on_startup": True,
    "task_soft_time_limit": 300,
    "task_time_limit": 360,
}

# Upstash and managed TLS Redis URLs use rediss:// and require explicit SSL settings in Celery
if settings.CELERY_BROKER_URL.startswith("rediss://"):
    conf_updates["broker_use_ssl"] = {"ssl_cert_reqs": ssl.CERT_REQUIRED}
if settings.CELERY_RESULT_BACKEND.startswith("rediss://"):
    conf_updates["redis_backend_use_ssl"] = {"ssl_cert_reqs": ssl.CERT_REQUIRED}

celery_app.conf.update(**conf_updates)
