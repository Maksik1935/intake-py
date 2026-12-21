"""Единственный предикат видимости заявок: список, карточка, дашборд, комментарии, файлы."""

from uuid import UUID

from sqlalchemy import ColumnElement, and_, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.deps import Principal
from app.errors import not_found
from app.models import IntakeRequest, Role, Status


def visible_to(actor: Principal) -> ColumnElement[bool]:
    if actor.role == Role.ADMIN:
        return true()
    if actor.role == Role.REVIEWER:
        return and_(IntakeRequest.reviewer_id == actor.id, IntakeRequest.status != Status.DRAFT)
    return IntakeRequest.client_id == actor.id


async def visible_request(
    db: AsyncSession, actor: Principal, request_id: UUID, *, lock: bool = False
) -> IntakeRequest:
    stmt = select(IntakeRequest).where(IntakeRequest.id == request_id, visible_to(actor))
    if lock:
        stmt = stmt.with_for_update()
    row = await db.scalar(stmt)
    if row is None:
        raise not_found()
    return row
