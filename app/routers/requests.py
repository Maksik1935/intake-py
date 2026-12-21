from uuid import UUID

from fastapi import APIRouter, Response
from sqlalchemy import func, select

from app import schemas
from app.access import visible_request, visible_to
from app.common import audit
from app.db import Db
from app.deps import AdminWrite, AnyUser, ClientWrite, Pages, ReviewerWrite
from app.errors import conflict, errors, invalid
from app.models import (
    EDITABLE,
    Category,
    IntakeRequest,
    ReviewComment,
    Role,
    Status,
    UserAccount,
    utcnow,
)

router = APIRouter(tags=["requests"])
ITEM = "/requests/{request_id}"


def with_category():
    return select(IntakeRequest, Category.name).join(
        Category, Category.id == IntakeRequest.category_id
    )


def to_read(row: IntakeRequest, category_name: str) -> schemas.Request:
    values = {c.name: getattr(row, c.name) for c in IntakeRequest.__table__.columns}
    return schemas.Request(**values, category_name=category_name)


async def read(db: Db, row: IntakeRequest) -> schemas.Request:
    await db.flush()
    name = await db.scalar(select(Category.name).where(Category.id == row.category_id))
    return to_read(row, name)


async def active_category(db: Db, category_id: UUID) -> Category | None:
    return await db.scalar(
        select(Category)
        .where(Category.id == category_id, Category.active)
        .with_for_update(read=True)
    )


@router.get(
    "/requests",
    response_model=schemas.Page[schemas.Request],
    operation_id="listRequests",
    summary="Найти заявки",
    responses=errors(401, 422, 503),
)
async def list_requests(
    actor: AnyUser,
    db: Db,
    paging: Pages,
    category_id: UUID | None = None,
    status: Status | None = None,
):
    """Клиент видит свои заявки, проверяющий — назначенные ему, администратор — все. Можно
    отфильтровать по статусу и категории."""
    filters = [visible_to(actor)]
    if category_id is not None:
        filters.append(IntakeRequest.category_id == category_id)
    if status is not None:
        filters.append(IntakeRequest.status == status)
    total = await db.scalar(select(func.count()).select_from(IntakeRequest).where(*filters))
    rows = await db.execute(
        with_category()
        .where(*filters)
        .order_by(IntakeRequest.updated_at.desc(), IntakeRequest.id.desc())
        .limit(paging.limit)
        .offset(paging.offset)
    )
    return schemas.Page[schemas.Request](
        items=[to_read(row, name) for row, name in rows],
        total=total,
        limit=paging.limit,
        offset=paging.offset,
    )


@router.post(
    "/requests",
    response_model=schemas.Request,
    status_code=201,
    operation_id="createRequest",
    summary="Создать черновик",
    responses=errors(401, 403, 409, 422, 503),
)
async def create_request(data: schemas.RequestCreate, actor: ClientWrite, db: Db):
    """Клиент выбирает активную категорию. Для сохранения черновика достаточно указать тему."""
    async with db.begin():
        # Блокировка пользователя не даёт сменить роль во время создания заявки.
        user = await db.get(UserAccount, actor.id, with_for_update=True)
        if user.role != Role.CLIENT or not user.active:
            raise conflict("INVALID_TRANSITION", "Роль пользователя изменилась")
        if await active_category(db, data.category_id) is None:
            raise invalid("category_id", "Выберите активную категорию")
        row = IntakeRequest(client_id=actor.id, **data.model_dump())
        db.add(row)
        await db.flush()
        audit(db, actor.id, row.id, "REQUEST_CREATED")
        result = await read(db, row)
    return result


@router.get(
    ITEM,
    response_model=schemas.Request,
    operation_id="getRequest",
    summary="Открыть заявку",
    responses=errors(401, 404, 422, 503),
)
async def get_request(request_id: UUID, actor: AnyUser, db: Db):
    """Возвращает карточку с названием категории. Файлы и переписка запрашиваются отдельно."""
    row = await visible_request(db, actor, request_id)
    return await read(db, row)


@router.patch(
    ITEM,
    response_model=schemas.Request,
    operation_id="updateRequest",
    summary="Сохранить правки",
    responses=errors(401, 403, 404, 409, 422, 503),
)
async def update_request(request_id: UUID, data: schemas.RequestPatch, actor: ClientWrite, db: Db):
    """Владелец может менять тему, описание и категорию черновика или заявки, возвращённой на
    уточнение."""
    async with db.begin():
        row = await visible_request(db, actor, request_id, lock=True)
        if row.status not in EDITABLE:
            raise conflict("INVALID_TRANSITION")
        changes = data.model_dump(exclude_unset=True)
        if changes.get("category_id", row.category_id) != row.category_id:
            if await active_category(db, changes["category_id"]) is None:
                raise invalid("category_id", "Выберите активную категорию")
        for key, value in changes.items():
            setattr(row, key, value)
        row.updated_at = utcnow()
        audit(db, actor.id, row.id, "REQUEST_UPDATED")
        result = await read(db, row)
    return result


@router.delete(
    ITEM,
    status_code=204,
    operation_id="deleteRequest",
    summary="Удалить черновик",
    responses=errors(401, 403, 404, 409, 422, 503),
)
async def delete_request(request_id: UUID, actor: ClientWrite, db: Db):
    """Владелец может удалить только черновик. Вложения удаляются вместе с ним."""
    async with db.begin():
        row = await visible_request(db, actor, request_id, lock=True)
        if row.status != Status.DRAFT:
            raise conflict("INVALID_TRANSITION")
        await db.delete(row)
        audit(db, actor.id, request_id, "REQUEST_DELETED")
    return Response(status_code=204)


async def transition(
    db: Db,
    actor,
    request_id: UUID,
    allowed: tuple[Status, ...],
    target: Status,
    action: str,
    reason: str | None = None,
) -> schemas.Request:
    async with db.begin():
        row = await visible_request(db, actor, request_id, lock=True)
        if row.status not in allowed:
            raise conflict("INVALID_TRANSITION")
        row.status = target
        row.updated_at = utcnow()
        if reason is not None:
            db.add(ReviewComment(request_id=row.id, author_id=actor.id, body=reason))
        audit(db, actor.id, row.id, action)
        result = await read(db, row)
    return result


@router.post(
    f"{ITEM}/submit",
    response_model=schemas.Request,
    operation_id="submit",
    summary="Отправить заявку",
    responses=errors(401, 403, 404, 409, 422, 503),
)
async def submit(
    request_id: UUID, actor: ClientWrite, db: Db, data: schemas.RequestPatch | None = None
):
    """Клиент может передать правки вместе с заявкой или отправить сохранённую версию без тела
    запроса. Нужны активная категория и описание от 10 символов. При повторной отправке
    проверяющий сохраняется."""
    async with db.begin():
        row = await visible_request(db, actor, request_id, lock=True)
        if row.status not in EDITABLE:
            raise conflict("INVALID_TRANSITION")
        changes = data.model_dump(exclude_unset=True) if data else {}
        title = changes.get("title", row.title)
        description = changes.get("description", row.description)
        category_id = changes.get("category_id", row.category_id)
        complete = len(title.strip()) >= 3 and len(description.strip()) >= 10
        if not complete or await active_category(db, category_id) is None:
            raise conflict("INCOMPLETE_DRAFT", "Нужны описание от 10 символов и активная категория")
        for key, value in changes.items():
            setattr(row, key, value)
        row.status = Status.SUBMITTED
        row.updated_at = utcnow()
        audit(db, actor.id, row.id, "REQUEST_SUBMITTED")
        result = await read(db, row)
    return result


@router.post(
    f"{ITEM}/assign",
    response_model=schemas.Request,
    operation_id="assign",
    summary="Назначить проверяющего",
    responses=errors(401, 403, 404, 409, 422, 503),
)
async def assign(request_id: UUID, data: schemas.Assignment, actor: AdminWrite, db: Db):
    """Администратор выбирает активного проверяющего. Переназначение возможно в статусах
    SUBMITTED, IN_REVIEW и CHANGES_REQUESTED. Статус сохраняется."""
    async with db.begin():
        row = await visible_request(db, actor, request_id, lock=True)
        if row.status not in (Status.SUBMITTED, Status.IN_REVIEW, Status.CHANGES_REQUESTED):
            raise conflict("INVALID_TRANSITION")
        reviewer = await db.get(UserAccount, data.reviewer_id, with_for_update=True)
        if reviewer is None or reviewer.role != Role.REVIEWER or not reviewer.active:
            raise invalid("reviewer_id", "Нужен действующий проверяющий")
        row.reviewer_id = reviewer.id
        row.updated_at = utcnow()
        audit(db, actor.id, row.id, "REVIEWER_ASSIGNED")
        result = await read(db, row)
    return result


@router.post(
    f"{ITEM}/start-review",
    response_model=schemas.Request,
    operation_id="startReview",
    summary="Начать рассмотрение",
    responses=errors(401, 403, 404, 409, 422, 503),
)
async def start_review(request_id: UUID, actor: ReviewerWrite, db: Db):
    """Назначенный проверяющий переводит отправленную заявку из SUBMITTED в IN_REVIEW."""
    return await transition(
        db, actor, request_id, (Status.SUBMITTED,), Status.IN_REVIEW, "REVIEW_STARTED"
    )


@router.post(
    f"{ITEM}/request-changes",
    response_model=schemas.Request,
    operation_id="requestChanges",
    summary="Запросить уточнения",
    responses=errors(401, 403, 404, 409, 422, 503),
)
async def request_changes(request_id: UUID, data: schemas.Reason, actor: ReviewerWrite, db: Db):
    """Проверяющий возвращает заявку из IN_REVIEW клиенту. Причина появляется в переписке,
    клиент может отредактировать заявку."""
    return await transition(
        db,
        actor,
        request_id,
        (Status.IN_REVIEW,),
        Status.CHANGES_REQUESTED,
        "CHANGES_REQUESTED",
        data.reason,
    )


@router.post(
    f"{ITEM}/complete",
    response_model=schemas.Request,
    operation_id="complete",
    summary="Завершить рассмотрение",
    responses=errors(401, 403, 404, 409, 422, 503),
)
async def complete_request(request_id: UUID, actor: ReviewerWrite, db: Db):
    """Проверяющий завершает рассмотрение заявки в статусе IN_REVIEW. Дальше доступно только
    чтение."""
    return await transition(
        db, actor, request_id, (Status.IN_REVIEW,), Status.COMPLETED, "REQUEST_COMPLETED"
    )


@router.post(
    f"{ITEM}/reject",
    response_model=schemas.Request,
    operation_id="reject",
    summary="Отклонить заявку",
    responses=errors(401, 403, 404, 409, 422, 503),
)
async def reject(request_id: UUID, data: schemas.Reason, actor: ReviewerWrite, db: Db):
    """Проверяющий отклоняет заявку в статусе IN_REVIEW. Клиент увидит причину в переписке."""
    return await transition(
        db,
        actor,
        request_id,
        (Status.IN_REVIEW,),
        Status.REJECTED,
        "REQUEST_REJECTED",
        data.reason,
    )
