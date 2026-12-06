from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.modules.players import service
from app.modules.players.schemas import PlayerCreate, PlayerProfile


router = APIRouter(prefix="/players", tags=["Players"])
SessionDependency = Annotated[AsyncSession, Depends(get_session)]


@router.post("", response_model=PlayerProfile, status_code=status.HTTP_201_CREATED)
async def create_player(body: PlayerCreate, session: SessionDependency) -> PlayerProfile:
    try:
        return await service.create_player(session, body.username)
    except service.UsernameTaken as error:
        raise HTTPException(status_code=409, detail="Username already exists") from error


@router.get("", response_model=list[PlayerProfile])
async def list_players(
    session: SessionDependency,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    return await service.list_players(session, limit=limit, offset=offset)


@router.get("/{player_id}", response_model=PlayerProfile)
async def get_player(player_id: UUID, session: SessionDependency) -> PlayerProfile:
    profile = await service.get_player(session, player_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Player not found")
    return profile
