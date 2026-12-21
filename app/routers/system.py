import asyncio
from uuid import UUID

from fastapi import APIRouter, Request
from sqlalchemy import func, select, text

from app import schemas
from app.access import visible_to
from app.common import paginate
from app.db import Db
from app.deps import Admin, AnyUser, Pages
from app.errors import AppError, errors
from app.models import AuditEvent, IntakeRequest, Status

router = APIRouter()


@router.get(
    "/health",
    response_model=schemas.Health,
    operation_id="health",
    tags=["health"],
    summary="Проверить API",
)
async def health():
    """Возвращает ok, если процесс API отвечает. Для проверки БД и Redis используйте /ready."""
    return schemas.Health(status="ok")


@router.get(
    "/ready",
    response_model=schemas.Health,
    operation_id="ready",
    tags=["health"],
    summary="Проверить готовность стенда",
    responses=errors(503),
)
async def ready(request: Request, db: Db):
    """Проверяет PostgreSQL и Redis. Если один из них не отвечает, возвращает 503."""
    try:
        async with asyncio.timeout(2):
            await db.execute(text("SELECT 1"))
            await request.app.state.redis.ping()
    except Exception as exc:
        raise AppError(503, "DEPENDENCY_UNAVAILABLE", "Сервис временно недоступен") from exc
    return schemas.Health(status="ok")


@router.get(
    "/dashboard",
    response_model=schemas.Dashboard,
    operation_id="dashboard",
    tags=["dashboard"],
    summary="Получить счётчики заявок",
    responses=errors(401, 503),
)
async def dashboard(actor: AnyUser, db: Db):
    """Число доступных пользователю заявок для каждого статуса, включая статусы без заявок."""
    rows = await db.execute(
        select(IntakeRequest.status, func.count())
        .where(visible_to(actor))
        .group_by(IntakeRequest.status)
    )
    counts = dict.fromkeys(Status, 0) | dict(rows.tuples().all())
    return schemas.Dashboard(**counts)


@router.get(
    "/audit-events",
    response_model=schemas.Page[schemas.Audit],
    operation_id="listAudit",
    tags=["audit-events"],
    summary="Посмотреть журнал действий",
    responses=errors(401, 403, 422, 503),
)
async def list_audit(_: Admin, db: Db, paging: Pages, target_id: UUID | None = None):
    """Администратор видит события от новых к старым. Фильтр target_id ограничивает выдачу одним
    объектом."""
    stmt = select(AuditEvent).order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
    if target_id is not None:
        stmt = stmt.where(AuditEvent.target_id == target_id)
    return await paginate(db, stmt, paging, schemas.Audit)
