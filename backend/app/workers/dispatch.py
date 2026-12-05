"""Durable leases: claims and retries are transactional PostgreSQL writes."""
from datetime import timedelta
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.crafting.domain import CraftingError
from app.modules.crafting.models import CraftingJob
from app.modules.crafting.schemas import JobSettle
from app.modules.crafting.service import complete_job
from app.modules.inventory.domain import InventoryError
from app.workers.domain import DispatchClaim, completion_key, next_retry_at


async def claim_due_jobs(
    session: AsyncSession, *, limit: int, lease_seconds: int,
    job_ids: tuple[UUID, ...] | None = None,
) -> list[DispatchClaim]:
    if not 1 <= limit <= 100 or not 1 <= lease_seconds <= 600:
        raise ValueError("Invalid dispatch batch or lease")
    async with session.begin():
        now = (await session.execute(select(func.clock_timestamp()))).scalar_one()
        statement = select(CraftingJob).where(
            CraftingJob.status == "pending",
            CraftingJob.ready_at <= now,
            CraftingJob.next_attempt_at <= now,
        )
        if job_ids is not None:
            # Internal scope for isolating integration tests, never a public API.
            statement = statement.where(CraftingJob.id.in_(job_ids))
        rows = (await session.scalars(
            statement.order_by(CraftingJob.next_attempt_at, CraftingJob.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        )).all()
        claims = []
        for row in rows:
            row.dispatch_token = uuid4()
            row.next_attempt_at = now + timedelta(seconds=lease_seconds)
            row.auto_attempts += 1
            claims.append(DispatchClaim(row.id, row.dispatch_token, row.auto_attempts))
        await session.flush()
    # Publish outside the transaction. A crash before publish leaves a finite lease.
    return claims


async def record_failure(
    session: AsyncSession, job_id: UUID, token: UUID, code: str,
) -> bool:
    """Only the current lease owner can alter retry metadata."""
    async with session.begin():
        job = (await session.scalars(
            select(CraftingJob).where(CraftingJob.id == job_id)
            .with_for_update().execution_options(populate_existing=True)
        )).one_or_none()
        if job is None or job.status != "pending" or job.dispatch_token != token:
            return False
        now = (await session.execute(select(func.clock_timestamp()))).scalar_one()
        job.next_attempt_at = next_retry_at(now, job.ready_at, job.auto_attempts)
        job.dispatch_token = None
        job.last_auto_error = code[:64]
        await session.flush()
    return True


async def process_claim(session: AsyncSession, job_id: UUID, token: UUID) -> str:
    """Settle using the existing service; every successful write remains atomic."""
    try:
        result = await complete_job(
            session, job_id, JobSettle(idempotency_key=completion_key(job_id)),
            dispatch_token=token,
        )
    except (CraftingError, InventoryError) as error:
        if error.code in {"job_inactive", "job_not_found", "stale_dispatch"}:
            return "ignored"
        # complete_job rolled back before this separate retry transaction.
        recorded = await record_failure(session, job_id, token, error.code)
        return f"deferred:{error.code}" if recorded else "ignored"
    return "replayed" if result.replayed else "completed"
