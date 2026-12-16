import logging
from concurrent.futures import ThreadPoolExecutor
from app.core.config import get_settings
from app.services.pipeline import process_document_job
from app.worker.celery_app import celery_app

logger = logging.getLogger("practice_desk.worker")

_local_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="pd-worker")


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
    """Enqueue job asynchronously to Celery (when configured) or local thread pool."""
    settings = get_settings()
    if not settings.USE_IN_PROCESS_WORKER:
        try:
            async_res = process_document_task.apply_async(args=[job_id])
            logger.info("Enqueued job=%s firm=%s to Celery task_id=%s", job_id, firm_id, async_res.id)
            return str(async_res.id)
        except Exception as exc:
            logger.warning("Celery enqueue failed (%s); falling back to local background thread pool", exc)

    _local_executor.submit(process_document_job, job_id)
    task_ref = f"local-thread-{job_id[:8]}"
    logger.info("Enqueued job=%s firm=%s to local background executor (%s)", job_id, firm_id, task_ref)
    return task_ref
