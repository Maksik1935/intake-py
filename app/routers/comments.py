from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import select

from app import schemas
from app.access import visible_request
from app.common import audit, paginate
from app.db import Db
from app.deps import AnyUser, Pages, Principal, writer
from app.errors import conflict, errors, forbidden
from app.models import FINAL, ReviewComment, Role, Status, utcnow

router = APIRouter(prefix="/requests/{request_id}/comments", tags=["requests"])
Author = Depends(writer(Role.CLIENT, Role.REVIEWER))


@router.get(
    "",
    response_model=schemas.Page[schemas.Comment],
    operation_id="listComments",
    summary="Получить переписку",
    responses=errors(401, 404, 422, 503),
)
async def list_comments(request_id: UUID, actor: AnyUser, db: Db, paging: Pages):
    """Сообщения отсортированы от старых к новым. Служебные заметки скрыты от клиента."""
    await visible_request(db, actor, request_id)
    stmt = (
        select(ReviewComment)
        .where(ReviewComment.request_id == request_id)
        .order_by(ReviewComment.created_at, ReviewComment.id)
    )
    if actor.role == Role.CLIENT:
        stmt = stmt.where(ReviewComment.internal.is_(False))
    return await paginate(db, stmt, paging, schemas.Comment)


@router.post(
    "",
    response_model=schemas.Comment,
    status_code=201,
    operation_id="createComment",
    summary="Добавить сообщение",
    responses=errors(401, 403, 404, 409, 422, 503),
)
async def create_comment(
    request_id: UUID,
    data: schemas.CommentCreate,
    db: Db,
    actor: Principal = Author,
):
    """Клиент и назначенный проверяющий могут писать после отправки и до закрытия заявки.
    Служебную заметку может добавить только проверяющий."""
    async with db.begin():
        row = await visible_request(db, actor, request_id, lock=True)
        if data.internal and actor.role == Role.CLIENT:
            raise forbidden()
        if row.status == Status.DRAFT or row.status in FINAL:
            raise conflict("INVALID_TRANSITION", "В этом статусе переписка закрыта")
        comment = ReviewComment(request_id=row.id, author_id=actor.id, **data.model_dump())
        db.add(comment)
        row.updated_at = utcnow()
        await db.flush()
        audit(db, actor.id, row.id, "COMMENT_ADDED")
        result = schemas.Comment.model_validate(comment)
    return result
