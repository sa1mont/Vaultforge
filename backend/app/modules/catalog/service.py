from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.models import ItemTemplate
from app.modules.catalog.schemas import ItemTemplateCreate, ItemTemplateRead


class ItemCodeTaken(Exception):
    pass


async def create_template(
    session: AsyncSession, body: ItemTemplateCreate,
) -> ItemTemplateRead:
    async with session.begin():
        statement = (
            insert(ItemTemplate)
            .values(id=uuid4(), **body.model_dump(mode="json"))
            .on_conflict_do_nothing(index_elements=[ItemTemplate.code])
            .returning(ItemTemplate)
        )

        item = (await session.execute(statement)).scalar_one_or_none()
        if item is None:
            raise ItemCodeTaken(body.code)

        result = ItemTemplateRead.model_validate(item)

    return result


async def list_templates(
    session: AsyncSession, limit: int, offset: int,
) -> list[ItemTemplateRead]:
    statement = (
        select(ItemTemplate)
        .order_by(ItemTemplate.code)
        .offset(offset)
        .limit(limit)
    )
    rows = (await session.scalars(statement)).all()
    return [ItemTemplateRead.model_validate(item) for item in rows]


async def get_template(
    session: AsyncSession, item_id: UUID,
) -> ItemTemplateRead | None:
    item = await session.get(ItemTemplate, item_id)
    return ItemTemplateRead.model_validate(item) if item else None
