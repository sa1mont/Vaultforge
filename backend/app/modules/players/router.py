from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.modules.auth.dependencies import (Actor, Admin, player_scope, inventory_owner, wallet_owner, listing_owner, job_owner, transaction_owner, purchase_owner)
from app.modules.players import service
from app.modules.auth.schemas import DirectoryEntry
from app.modules.players.models import Player
from sqlalchemy import select
from app.modules.players.schemas import PlayerCreate, PlayerProfile


router = APIRouter(prefix="/players", tags=["Players"])
SessionDependency = Annotated[AsyncSession, Depends(get_session)]


@router.post("", response_model=PlayerProfile, status_code=status.HTTP_201_CREATED)
async def create_player(body: PlayerCreate, actor: Admin, session: SessionDependency) -> PlayerProfile:
    try:
        return await service.create_player(session, body.username)
    except service.UsernameTaken as error:
        raise HTTPException(status_code=409, detail="Username already exists") from error


@router.get("", response_model=list[PlayerProfile])
async def list_players(
    actor: Actor, session: SessionDependency,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    if actor.role != "admin":
        profile = await service.get_player(session, actor.player_id)
        return [profile] if profile is not None and offset == 0 else []
    return await service.list_players(session, limit=limit, offset=offset)


@router.get("/directory", response_model=list[DirectoryEntry])
async def player_directory(actor: Actor, session: SessionDependency,
                           limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)):
    rows = (await session.execute(select(Player.id, Player.username).order_by(Player.username, Player.id).limit(limit).offset(offset))).all()
    return [DirectoryEntry(id=row.id, username=row.username) for row in rows]


@router.get("/{player_id}", response_model=PlayerProfile)
async def get_player(player_id: UUID, actor: Actor, session: SessionDependency) -> PlayerProfile:
    player_scope(actor, player_id)
    profile = await service.get_player(session, player_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Player not found")
    return profile
