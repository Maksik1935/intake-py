import logging
from uuid import UUID

from fastapi import APIRouter, Request, Response
from pydantic import TypeAdapter
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app import schemas
from app.common import audit, paginate
from app.db import Db
from app.deps import AdminWrite, AnyUser, Pages
from app.errors import conflict, errors, forbidden, not_found
from app.models import Category, IntakeRequest, Role

router = APIRouter(prefix="/categories", tags=["categories"])
log = logging.getLogger("intake.cache")

CACHE_KEY = "intake:categories:active:v1"
CACHE_TTL = 300
cached_list = TypeAdapter(list[schemas.Category])


def ordered():
    return select(Category).order_by(Category.name, Category.id)


async def active_categories(redis: Redis, db: Db) -> list[schemas.Category]:
    try:
        raw = await redis.get(CACHE_KEY)
        if raw is not None:
            log.debug("category cache hit")
            return cached_list.validate_json(raw)
    except RedisError:
        log.warning("category cache read failed")
    log.debug("category cache miss")
    rows = await db.scalars(ordered().where(Category.active))
    items = [schemas.Category.model_validate(row) for row in rows]
    try:
        await redis.set(CACHE_KEY, cached_list.dump_json(items), ex=CACHE_TTL)
    except RedisError:
        log.warning("category cache write failed")
    return items


async def invalidate(redis: Redis) -> None:
    try:
        await redis.delete(CACHE_KEY)
    except RedisError:
        # Запись уже сохранена; устаревание ограничено TTL.
        log.warning("category cache invalidation failed")


def duplicate(exc: IntegrityError) -> bool:
    return "uq_category_name" in str(exc.orig) or "category.name" in str(exc.orig)


@router.get(
    "",
    response_model=schemas.Page[schemas.Category],
    operation_id="listCategories",
    summary="Получить список категорий",
    responses=errors(401, 403, 422, 503),
)
async def list_categories(
    request: Request, actor: AnyUser, db: Db, paging: Pages, include_inactive: bool = False
):
    """По умолчанию видны активные категории. Администратор может включить неактивные через
    include_inactive."""
    if include_inactive:
        if actor.role != Role.ADMIN:
            raise forbidden()
        return await paginate(db, ordered(), paging, schemas.Category)
    items = await active_categories(request.app.state.redis, db)
    return schemas.Page[schemas.Category](
        items=items[paging.offset : paging.offset + paging.limit],
        total=len(items),
        limit=paging.limit,
        offset=paging.offset,
    )


@router.post(
    "",
    response_model=schemas.Category,
    status_code=201,
    operation_id="createCategory",
    summary="Добавить категорию",
    responses=errors(401, 403, 409, 422, 503),
)
async def create_category(
    data: schemas.CategoryCreate, request: Request, actor: AdminWrite, db: Db
):
    """Администратор создаёт активную категорию с уникальным названием."""
    try:
        async with db.begin():
            row = Category(**data.model_dump())
            db.add(row)
            await db.flush()
            await db.refresh(row)
            audit(db, actor.id, row.id, "CATEGORY_CREATED")
            result = schemas.Category.model_validate(row)
    except IntegrityError as exc:
        if duplicate(exc):
            raise conflict("CATEGORY_EXISTS", "Категория с таким названием уже есть") from exc
        raise
    await invalidate(request.app.state.redis)
    return result


@router.get(
    "/{category_id}",
    response_model=schemas.Category,
    operation_id="getCategory",
    summary="Получить категорию",
    responses=errors(401, 404, 422, 503),
)
async def get_category(category_id: UUID, actor: AnyUser, db: Db):
    """Неактивные категории доступны только администратору."""
    row = await db.get(Category, category_id)
    if row is None or (not row.active and actor.role != Role.ADMIN):
        raise not_found()
    return row


@router.patch(
    "/{category_id}",
    response_model=schemas.Category,
    operation_id="updateCategory",
    summary="Изменить категорию",
    responses=errors(401, 403, 404, 409, 422, 503),
)
async def update_category(
    category_id: UUID, data: schemas.CategoryPatch, request: Request, actor: AdminWrite, db: Db
):
    """Администратор может переименовать категорию, изменить описание или выключить её для новых
    заявок."""
    try:
        async with db.begin():
            row = await db.get(Category, category_id, with_for_update=True)
            if row is None:
                raise not_found()
            for key, value in data.model_dump(exclude_unset=True).items():
                setattr(row, key, value)
            audit(db, actor.id, row.id, "CATEGORY_UPDATED")
            await db.flush()
            result = schemas.Category.model_validate(row)
    except IntegrityError as exc:
        if duplicate(exc):
            raise conflict("CATEGORY_EXISTS", "Категория с таким названием уже есть") from exc
        raise
    await invalidate(request.app.state.redis)
    return result


@router.delete(
    "/{category_id}",
    status_code=204,
    operation_id="deleteCategory",
    summary="Удалить категорию",
    responses=errors(401, 403, 404, 409, 422, 503),
)
async def delete_category(category_id: UUID, request: Request, actor: AdminWrite, db: Db):
    """Администратор может удалить категорию без заявок. Для используемой категории вернётся
    409, её можно выключить."""
    in_use = conflict("CATEGORY_IN_USE", "Категория используется, её можно только выключить")
    try:
        async with db.begin():
            row = await db.get(Category, category_id, with_for_update=True)
            if row is None:
                raise not_found()
            if await db.scalar(
                select(func.count())
                .select_from(IntakeRequest)
                .where(IntakeRequest.category_id == category_id)
            ):
                raise in_use
            await db.delete(row)
            audit(db, actor.id, category_id, "CATEGORY_DELETED")
    except IntegrityError as exc:
        raise in_use from exc
    await invalidate(request.app.state.redis)
    return Response(status_code=204)
