from uuid import UUID

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.deps import Paging
from app.models import AuditEvent
from app.schemas import Page


def audit(db: AsyncSession, actor_id: UUID | None, target_id: UUID, action: str) -> None:
    db.add(AuditEvent(actor_id=actor_id, target_id=target_id, action=action))


async def paginate(db: AsyncSession, stmt: Select, paging: Paging, item: type) -> Page:
    total = await db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
    rows = await db.scalars(stmt.limit(paging.limit).offset(paging.offset))
    return Page[item](
        items=[item.model_validate(row) for row in rows],
        total=total,
        limit=paging.limit,
        offset=paging.offset,
    )
