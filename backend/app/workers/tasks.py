"""Synchronous Celery entry points with a dedicated async DB runtime."""
import asyncio
from uuid import UUID

from celery.utils.log import get_task_logger
from kombu.exceptions import OperationalError as BrokerError
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import get_settings
from app.db import models  # noqa: F401 — register all FK targets
from app.workers.celery_app import celery_app
from app.workers.dispatch import claim_due_jobs, process_claim
from app.workers.runtime import worker_sessions

logger = get_task_logger(__name__)
settings = get_settings()


async def _claim():
    async with worker_sessions() as sessions:
        async with sessions() as session:
            return await claim_due_jobs(
                session, limit=settings.crafting_scan_batch_size,
                lease_seconds=settings.crafting_dispatch_lease_seconds,
            )


async def _process(job_id: UUID, token: UUID):
    async with worker_sessions() as sessions:
        async with sessions() as session:
            return await process_claim(session, job_id, token)


@celery_app.task(name="vaultforge.crafting.scan_due", ignore_result=True)
def scan_due_jobs():
    claims = asyncio.run(_claim())
    published = 0
    for claim in claims:
        try:
            complete_crafting_job.apply_async(
                args=[str(claim.job_id), str(claim.token)],
                queue="crafting", expires=settings.crafting_dispatch_lease_seconds,
            )
            published += 1
        except (BrokerError, OSError):
            # Delivery may have succeeded before an error was received.
            # Do not release the lease early; the next sweep will recover it.
            logger.exception("Broker publish failed; remaining leases will expire")
            break
    if claims:
        logger.info("crafting scan claimed=%d published=%d", len(claims), published)


@celery_app.task(bind=True, name="vaultforge.crafting.complete", ignore_result=True, max_retries=3)
def complete_crafting_job(self, job_id: str, token: str):
    try:
        outcome = asyncio.run(_process(UUID(job_id), UUID(token)))
    except (SQLAlchemyError, OSError, TimeoutError) as error:
        # Short infrastructure retries. A persistent failure is recovered when
        # the DB lease expires, even if Celery exhausts these attempts.
        attempt = self.request.retries
        logger.exception("crafting db failure job=%s retry=%s", job_id, attempt)
        raise self.retry(exc=error, countdown=min(30, 5 * 2 ** attempt))
    logger.info("crafting job=%s outcome=%s", job_id, outcome)
