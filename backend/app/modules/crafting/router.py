from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.modules.auth.dependencies import (Actor, Admin, player_scope, inventory_owner, wallet_owner, listing_owner, job_owner, transaction_owner, purchase_owner)
from app.modules.crafting import service
from app.modules.crafting.domain import CraftingError, JobStatus
from app.modules.crafting.schemas import JobRead, JobResult, JobSettle, JobStart, QueueRead, RecipeCreate, RecipeRead
from app.modules.inventory.domain import InventoryError


router = APIRouter(prefix="/crafting", tags=["Crafting"])
SessionDependency = Annotated[AsyncSession, Depends(get_session)]


def _http_error(error: CraftingError | InventoryError) -> HTTPException:
    if error.code in {"item_not_found", "recipe_not_found", "job_not_found", "inventory_not_found"}:
        status = 404
    elif error.code in {"invalid_recipe", "duplicate_material", "invalid_batch", "batch_limit"}:
        status = 422
    else:
        status = 409
    return HTTPException(status_code=status, detail={"code": error.code, "message": error.message})


@router.post("/recipes", response_model=RecipeRead, status_code=201)
async def create_recipe(body: RecipeCreate, actor: Admin, session: SessionDependency):
    try:
        return await service.create_recipe(session, body)
    except CraftingError as error:
        raise _http_error(error) from error


@router.get("/recipes", response_model=list[RecipeRead])
async def list_recipes(actor: Actor, session: SessionDependency, limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)):
    return await service.list_recipes(session, limit, offset)


@router.get("/recipes/{recipe_id}", response_model=RecipeRead)
async def get_recipe(recipe_id: UUID, actor: Actor, session: SessionDependency):
    try:
        return await service.get_recipe(session, recipe_id)
    except CraftingError as error:
        raise _http_error(error) from error


@router.post("/jobs", response_model=JobResult, status_code=201, responses={200: {"model": JobResult, "description": "Idempotent replay"}})
async def start_job(body: JobStart, actor: Actor, session: SessionDependency, response: Response):
    await inventory_owner(actor, body.source_inventory_id)
    if body.output_inventory_id is not None:
        await inventory_owner(actor, body.output_inventory_id)
    try:
        result = await service.start_job(session, body)
    except (CraftingError, InventoryError) as error:
        raise _http_error(error) from error
    if result.replayed:
        response.status_code = 200
    return result


@router.get("/jobs", response_model=list[JobRead])
async def list_jobs(
    actor: Actor, session: SessionDependency, player_id: UUID | None = None,
    job_status: JobStatus | None = Query(None, alias="status"),
    ready_only: bool = False, limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0),
):
    player_id = player_scope(actor, player_id)
    return await service.list_jobs(
        session, player_id=player_id, status=job_status, ready_only=ready_only, limit=limit, offset=offset,
    )


@router.get("/jobs/{job_id}", response_model=JobRead)
async def get_job(job_id: UUID, actor: Actor, session: SessionDependency):
    await job_owner(actor, job_id)
    try:
        return await service.get_job(session, job_id)
    except CraftingError as error:
        raise _http_error(error) from error


@router.post("/jobs/{job_id}/complete", response_model=JobResult)
async def complete_job(job_id: UUID, body: JobSettle, actor: Actor, session: SessionDependency):
    await job_owner(actor, job_id)
    if body.inventory_id is not None:
        await inventory_owner(actor, body.inventory_id)
    try:
        return await service.complete_job(session, job_id, body)
    except (CraftingError, InventoryError) as error:
        raise _http_error(error) from error


@router.post("/jobs/{job_id}/cancel", response_model=JobResult)
async def cancel_job(job_id: UUID, body: JobSettle, actor: Actor, session: SessionDependency):
    await job_owner(actor, job_id)
    if body.inventory_id is not None:
        await inventory_owner(actor, body.inventory_id)
    try:
        return await service.cancel_job(session, job_id, body)
    except (CraftingError, InventoryError) as error:
        raise _http_error(error) from error



@router.get("/queue", response_model=QueueRead)
async def queue_state(actor: Admin, session: SessionDependency):
    return await service.get_queue_state(session)
