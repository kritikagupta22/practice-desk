import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from app.core.config import get_settings
from app.services.pipeline import process_document_job
from app.worker.celery_app import celery_app

logger = logging.getLogger("practice_desk.worker")

_executor_lock = threading.Lock()
_local_executor: ThreadPoolExecutor | None = None
_local_executor_workers: int | None = None


def _get_local_executor() -> ThreadPoolExecutor:
    global _local_executor, _local_executor_workers
    concurrency = max(1, int(get_settings().IN_PROCESS_WORKER_CONCURRENCY))
    with _executor_lock:
        if _local_executor is None or _local_executor_workers != concurrency:
            _local_executor = ThreadPoolExecutor(
                max_workers=concurrency,
                thread_name_prefix="pd-worker",
            )
            _local_executor_workers = concurrency
        return _local_executor


@celery_app.task(name="practice_desk.process_document_job", bind=True)
def process_document_task(self, job_id: str) -> dict:
    job = process_document_job(job_id)
    return {
        "job_id": job.id,
        "document_id": job.document_id,
        "status": job.status.value,
        "detailed_stage": job.detailed_stage.value,
        "retry_count": job.retry_count,
    }


def enqueue_document_job(job_id: str, firm_id: str) -> str:
    """Enqueue job asynchronously to Celery (when configured) or bounded in-process thread pool."""
    settings = get_settings()
    if not settings.USE_IN_PROCESS_WORKER:
        try:
            async_res = process_document_task.apply_async(args=[job_id])
            logger.info("Enqueued job=%s firm=%s to Celery task_id=%s", job_id, firm_id, async_res.id)
            return str(async_res.id)
        except Exception as exc:
            logger.warning("Celery enqueue failed (%s); falling back to bounded in-process executor", exc)

    _get_local_executor().submit(process_document_job, job_id)
    task_ref = f"local-thread-{job_id[:8]}"
    logger.info(
        "Enqueued job=%s firm=%s to bounded in-process executor (max_workers=%s, ref=%s)",
        job_id,
        firm_id,
        settings.IN_PROCESS_WORKER_CONCURRENCY,
        task_ref,
    )
    return task_ref
