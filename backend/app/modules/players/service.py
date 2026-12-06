from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.events.service import emit_event

from app.modules.inventory.models import Inventory
from app.modules.players.models import Player
from app.modules.players.schemas import InventorySummary, PlayerProfile


DEFAULT_BAG_CAPACITY = 20


class UsernameTaken(Exception):
    """The unique username constraint rejected the requested profile."""


async def create_player(session: AsyncSession, username: str) -> PlayerProfile:
    # Use a single transaction. A concurrent duplicate insert is handled
    # by PostgreSQL rather than a vulnerable SELECT-then-INSERT check.
    async with session.begin():
        statement = (
            insert(Player)
            .values(id=uuid4(), username=username)
            .on_conflict_do_nothing(index_elements=[Player.username])
            .returning(Player.id, Player.username, Player.created_at)
        )
        player = (await session.execute(statement)).one_or_none()

        if player is None:
            raise UsernameTaken(username)

        inventory = Inventory(
            id=uuid4(),
            player_id=player.id,
            kind="bag",
            capacity=DEFAULT_BAG_CAPACITY,
        )
        session.add(inventory)
        await session.flush()

        emit_event(session, "player.created", "player", player.id, [player.id], {
            "inventory_id": str(inventory.id), "username": player.username,
        })
        profile = PlayerProfile(
            id=player.id,
            username=player.username,
            created_at=player.created_at,
            inventory=InventorySummary(
                id=inventory.id,
                kind=inventory.kind,
                capacity=inventory.capacity,
            ),
        )

    # This line is reached only after the transaction has committed.
    return profile


async def get_player(session: AsyncSession, player_id: UUID) -> PlayerProfile | None:
    statement = (
        select(Player, Inventory)
        .join(Inventory, Inventory.player_id == Player.id)
        .where(Player.id == player_id, Inventory.kind == "bag")
    )
    row = (await session.execute(statement)).one_or_none()

    if row is None:
        return None

    player, inventory = row

    return PlayerProfile(
        id=player.id,
        username=player.username,
        created_at=player.created_at,
        inventory=InventorySummary(
            id=inventory.id,
            kind=inventory.kind,
            capacity=inventory.capacity,
        ),
    )


async def list_players(session: AsyncSession, *, limit: int = 100, offset: int = 0) -> list[PlayerProfile]:
    statement = (
        select(Player, Inventory)
        .join(Inventory, Inventory.player_id == Player.id)
        .where(Inventory.kind == "bag")
        .order_by(Player.username, Player.id)
        .limit(limit).offset(offset)
    )
    rows = (await session.execute(statement)).all()
    return [
        PlayerProfile(
            id=player.id, username=player.username, created_at=player.created_at,
            inventory=InventorySummary(id=bag.id, kind=bag.kind, capacity=bag.capacity),
        )
        for player, bag in rows
    ]
