from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.events.service import emit_event

from app.modules.catalog.models import ItemTemplate
from app.modules.crafting.domain import (
    CraftPlan, CraftingError, Material, calculate_ready_at, check_settlement, plan_craft,
)
from app.modules.crafting.models import CraftingCommand, CraftingJob, Recipe, RecipeInput, RecipeOutput
from app.modules.crafting.schemas import (
    JobMaterial, JobRead, JobResult, JobSettle, JobStart, QueueRead, RecipeCreate, RecipeMaterial, RecipeRead,
)
from app.modules.inventory import service as inventory


async def _clock(session: AsyncSession) -> datetime:
    # Unlike now(), clock_timestamp() observes the actual database time after lock waits.
    return (await session.execute(select(func.clock_timestamp()))).scalar_one()


def _materials(lines) -> tuple[Material, ...]:
    return tuple(Material(line.item_template_id, line.quantity) for line in lines)


async def _load_recipes(session: AsyncSession, recipes: list[Recipe]) -> dict[UUID, RecipeRead]:
    if not recipes:
        return {}
    ids = [recipe.id for recipe in recipes]
    inputs: dict[UUID, list[RecipeMaterial]] = {key: [] for key in ids}
    outputs: dict[UUID, list[RecipeMaterial]] = {key: [] for key in ids}
    for model, target in ((RecipeInput, inputs), (RecipeOutput, outputs)):
        rows = (await session.scalars(
            select(model).where(model.recipe_id.in_(ids)).order_by(model.recipe_id, model.item_template_id)
        )).all()
        for row in rows:
            target[row.recipe_id].append(RecipeMaterial.model_validate(row))
    return {
        recipe.id: RecipeRead(
            id=recipe.id, code=recipe.code, name=recipe.name, duration_seconds=recipe.duration_seconds,
            created_at=recipe.created_at, inputs=inputs[recipe.id], outputs=outputs[recipe.id],
        )
        for recipe in recipes
    }


async def create_recipe(session: AsyncSession, body: RecipeCreate) -> RecipeRead:
    # Recipes are immutable. Changing a recipe means creating a new code/version.
    plan = plan_craft(_materials(body.inputs), _materials(body.outputs), body.duration_seconds, 1)
    async with session.begin():
        ids = {line.item_template_id for line in (*plan.inputs, *plan.outputs)}
        known = set((await session.scalars(select(ItemTemplate.id).where(ItemTemplate.id.in_(ids)))).all())
        if known != ids:
            raise CraftingError("item_not_found", "One or more recipe templates do not exist")
        row = (await session.execute(
            insert(Recipe)
            .values(id=uuid4(), code=body.code, name=body.name, duration_seconds=body.duration_seconds)
            .on_conflict_do_nothing(index_elements=[Recipe.code])
            .returning(Recipe)
        )).scalar_one_or_none()
        if row is None:
            raise CraftingError("recipe_code_taken", "Recipe code is already in use")
        for model, lines in ((RecipeInput, plan.inputs), (RecipeOutput, plan.outputs)):
            session.add_all([
                model(recipe_id=row.id, item_template_id=line.item_template_id, quantity=line.quantity)
                for line in lines
            ])
        await session.flush()
        return RecipeRead(
            id=row.id, code=row.code, name=row.name, duration_seconds=row.duration_seconds,
            created_at=row.created_at,
            inputs=[RecipeMaterial.model_validate(line) for line in plan.inputs],
            outputs=[RecipeMaterial.model_validate(line) for line in plan.outputs],
        )


async def get_recipe(session: AsyncSession, recipe_id: UUID) -> RecipeRead:
    recipe = await session.get(Recipe, recipe_id, populate_existing=True)
    if recipe is None:
        raise CraftingError("recipe_not_found", "Recipe not found")
    return (await _load_recipes(session, [recipe]))[recipe_id]


async def list_recipes(session: AsyncSession, limit: int, offset: int) -> list[RecipeRead]:
    rows = list((await session.scalars(
        select(Recipe).order_by(Recipe.code).limit(limit).offset(offset),
    )).all())
    views = await _load_recipes(session, rows)
    return [views[row.id] for row in rows]


def _job_plan(recipe: RecipeRead, batch_size: int) -> CraftPlan:
    return plan_craft(_materials(recipe.inputs), _materials(recipe.outputs), recipe.duration_seconds, batch_size)


def _job_view(job: CraftingJob, plan: CraftPlan) -> JobRead:
    if job.duration_seconds != plan.duration_seconds:
        raise CraftingError("invalid_job_state", "Recipe no longer matches job")
    return JobRead(
        id=job.id, player_id=job.player_id, recipe_id=job.recipe_id,
        source_inventory_id=job.source_inventory_id, output_inventory_id=job.output_inventory_id,
        settled_inventory_id=job.settled_inventory_id, batch_size=job.batch_size,
        duration_seconds=job.duration_seconds, status=job.status, started_at=job.started_at,
        ready_at=job.ready_at, finished_at=job.finished_at,
        inputs=[JobMaterial.model_validate(line) for line in plan.inputs],
        outputs=[JobMaterial.model_validate(line) for line in plan.outputs],
        next_attempt_at=job.next_attempt_at, auto_attempts=job.auto_attempts,
        last_auto_error=job.last_auto_error,
    )


async def _reserve_command(
    session: AsyncSession, key: UUID, kind: str, request_data: dict,
) -> tuple[CraftingCommand, JobResult | None]:
    if not session.in_transaction():
        raise RuntimeError("Crafting command requires a transaction")
    row = (await session.execute(
        insert(CraftingCommand)
        .values(idempotency_key=key, kind=kind, request_data=request_data)
        .on_conflict_do_nothing(index_elements=[CraftingCommand.idempotency_key])
        .returning(CraftingCommand)
    )).scalar_one_or_none()
    if row is not None:
        return row, None
    previous = await session.get(CraftingCommand, key, populate_existing=True)
    if previous is None:
        raise CraftingError("retry_required", "Retry with the same idempotency key")
    if previous.kind != kind or previous.request_data != request_data:
        raise CraftingError("idempotency_conflict", "Key belongs to another crafting command")
    if previous.response_data is None:
        raise CraftingError("retry_required", "Stored command has no completed response")
    return previous, JobResult.model_validate({**previous.response_data, "replayed": True})


async def _save_result(session: AsyncSession, command: CraftingCommand, job: CraftingJob, plan: CraftPlan) -> JobResult:
    result = JobResult(job=_job_view(job, plan))
    event_type = {"pending": "crafting.started", "completed": "crafting.completed", "cancelled": "crafting.cancelled"}[job.status]
    emit_event(session, event_type, "crafting_job", job.id, [job.player_id], {
        "recipe_id": str(job.recipe_id), "batch_size": job.batch_size,
        "status": job.status, "source_inventory_id": str(job.source_inventory_id),
        "output_inventory_id": str(job.output_inventory_id),
        "settled_inventory_id": str(job.settled_inventory_id) if job.settled_inventory_id else None,
        "outputs": [line.model_dump(mode="json") for line in result.job.outputs],
    })
    command.response_data = result.model_dump(mode="json")
    await session.flush()
    return result


async def start_job(session: AsyncSession, body: JobStart) -> JobResult:
    async with session.begin():
        # Normalize the default output bag so omission and an explicit source ID are equivalent.
        output_id = body.output_inventory_id or body.source_inventory_id
        data = body.model_dump(mode="json", exclude={"idempotency_key"})
        data["output_inventory_id"] = str(output_id)
        command, replay = await _reserve_command(session, body.idempotency_key, "start", data)
        if replay is not None:
            return replay

        recipe = await get_recipe(session, body.recipe_id)
        plan = _job_plan(recipe, body.batch_size)
        locked = await inventory.lock_inventories(session, body.source_inventory_id, output_id)
        source, output = locked[body.source_inventory_id], locked[output_id]
        if source.player_id != output.player_id:
            raise CraftingError("ownership_mismatch", "Source and output inventories must belong to the same player")

        # All materials must be available in the source inventory at once.
        await inventory.remove_requirements_in_transaction(
            session, source, {line.item_template_id: line.quantity for line in plan.inputs},
        )
        started_at = await _clock(session)
        ready_at = calculate_ready_at(started_at, plan.duration_seconds)
        job = CraftingJob(
            id=uuid4(), player_id=source.player_id, recipe_id=recipe.id,
            source_inventory_id=source.id, output_inventory_id=output.id, settled_inventory_id=None,
            batch_size=body.batch_size, duration_seconds=plan.duration_seconds,
            status="pending", started_at=started_at,
            ready_at=ready_at, finished_at=None,
            next_attempt_at=ready_at, dispatch_token=None, auto_attempts=0, last_auto_error=None,
        )
        session.add(job)
        await session.flush()
        return await _save_result(session, command, job, plan)


async def _lock_job(session: AsyncSession, job_id: UUID) -> CraftingJob:
    job = (await session.scalars(
        select(CraftingJob).where(CraftingJob.id == job_id)
        .with_for_update().execution_options(populate_existing=True)
    )).one_or_none()
    if job is None:
        raise CraftingError("job_not_found", "Crafting job not found")
    return job


async def settle_job(
    session: AsyncSession, job_id: UUID, body: JobSettle, action: Literal["complete", "cancel"],
    *, dispatch_token: UUID | None = None,
) -> JobResult:
    async with session.begin():
        data = body.model_dump(mode="json", exclude={"idempotency_key"})
        data["job_id"] = str(job_id)
        command, replay = await _reserve_command(session, body.idempotency_key, action, data)
        if replay is not None:
            return replay

        # Every finalization locks the job before the destination inventory.
        job = await _lock_job(session, job_id)
        if dispatch_token is not None and job.dispatch_token != dispatch_token:
            raise CraftingError("stale_dispatch", "Dispatch lease has been superseded")
        now = await _clock(session)
        check_settlement(job.status, action, job.ready_at, now)
        target_id = body.inventory_id or (
            job.output_inventory_id if action == "complete" else job.source_inventory_id
        )
        target = (await inventory.lock_inventories(session, target_id))[target_id]
        if target.player_id != job.player_id:
            raise CraftingError("ownership_mismatch", "Items must stay with the job owner")
        recipe = await get_recipe(session, job.recipe_id)
        plan = _job_plan(recipe, job.batch_size)
        # The same transaction either credits every output/refund or none of them.
        lines = plan.outputs if action == "complete" else plan.inputs
        for line in lines:
            await inventory.add_items_in_transaction(session, target, line.item_template_id, line.quantity)

        # Read database time before touching the constrained state fields:
        # a query can trigger ORM autoflush (including Core queries in SQLAlchemy 2.1).
        finished_at = max(await _clock(session), now, job.started_at)
        job.status = "completed" if action == "complete" else "cancelled"
        job.settled_inventory_id = target.id
        job.finished_at = finished_at
        job.next_attempt_at = None
        job.dispatch_token = None
        job.last_auto_error = None
        await session.flush()
        return await _save_result(session, command, job, plan)


async def complete_job(
    session: AsyncSession, job_id: UUID, body: JobSettle,
    *, dispatch_token: UUID | None = None,
) -> JobResult:
    """API or worker: both use the same atomic completion path."""
    return await settle_job(session, job_id, body, "complete", dispatch_token=dispatch_token)


async def cancel_job(session: AsyncSession, job_id: UUID, body: JobSettle) -> JobResult:
    return await settle_job(session, job_id, body, "cancel")


async def get_job(session: AsyncSession, job_id: UUID) -> JobRead:
    job = await session.get(CraftingJob, job_id, populate_existing=True)
    if job is None:
        raise CraftingError("job_not_found", "Crafting job not found")
    recipe = await get_recipe(session, job.recipe_id)
    return _job_view(job, _job_plan(recipe, job.batch_size))


async def list_jobs(
    session: AsyncSession, *, player_id: UUID | None, status: str | None,
    ready_only: bool, limit: int, offset: int,
) -> list[JobRead]:
    statement = select(CraftingJob)
    if player_id is not None:
        statement = statement.where(CraftingJob.player_id == player_id)
    if status is not None:
        statement = statement.where(CraftingJob.status == status)
    if ready_only:
        statement = statement.where(CraftingJob.status == "pending", CraftingJob.ready_at <= func.statement_timestamp())
    jobs = list((await session.scalars(
        statement.order_by(CraftingJob.ready_at, CraftingJob.id).limit(limit).offset(offset),
    )).all())
    if not jobs:
        return []
    recipes = list((await session.scalars(
        select(Recipe).where(Recipe.id.in_({job.recipe_id for job in jobs})),
    )).all())
    views = await _load_recipes(session, recipes)
    return [_job_view(job, _job_plan(views[job.recipe_id], job.batch_size)) for job in jobs]



async def get_queue_state(session: AsyncSession) -> QueueRead:
    now = func.statement_timestamp()
    ready = CraftingJob.ready_at <= now
    statement = select(
        func.count().label("pending"),
        func.count().filter(CraftingJob.ready_at > now).label("waiting"),
        func.count().filter(ready, CraftingJob.next_attempt_at <= now).label("due"),
        func.count().filter(ready, CraftingJob.next_attempt_at > now, CraftingJob.dispatch_token.is_not(None)).label("leased"),
        func.count().filter(ready, CraftingJob.next_attempt_at > now, CraftingJob.dispatch_token.is_(None)).label("retry_waiting"),
    ).select_from(CraftingJob).where(CraftingJob.status == "pending")
    row = (await session.execute(statement)).mappings().one()
    return QueueRead(**row)
