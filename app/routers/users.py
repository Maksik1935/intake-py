from uuid import UUID

from fastapi import APIRouter
from sqlalchemy import func, or_, select

from app import schemas
from app.common import audit, paginate
from app.db import Db
from app.deps import Admin, AdminWrite, Pages
from app.errors import conflict, errors, forbidden, not_found
from app.models import FINAL, IntakeRequest, Role, UserAccount

router = APIRouter(prefix="/users", tags=["users"])


@router.get(
    "",
    response_model=schemas.Page[schemas.User],
    operation_id="listUsers",
    summary="Найти пользователей",
    responses=errors(401, 403, 422, 503),
)
async def list_users(
    _: Admin, db: Db, paging: Pages, role: Role | None = None, active: bool | None = None
):
    """Администратор может фильтровать список по роли и активности."""
    stmt = select(UserAccount).order_by(UserAccount.email, UserAccount.id)
    if role is not None:
        stmt = stmt.where(UserAccount.role == role)
    if active is not None:
        stmt = stmt.where(UserAccount.active == active)
    return await paginate(db, stmt, paging, schemas.User)


@router.patch(
    "/{user_id}",
    response_model=schemas.User,
    operation_id="updateUser",
    summary="Изменить роль или активность",
    responses=errors(401, 403, 404, 409, 422, 503),
)
async def update_user(user_id: UUID, data: schemas.UserPatch, actor: AdminWrite, db: Db):
    """Администратор может менять роли CLIENT и REVIEWER у пользователей без заявок и
    назначений. Нельзя отключить сотрудника с незавершёнными назначениями. Изменение
    завершает прежние сессии."""
    async with db.begin():
        user = await db.get(UserAccount, user_id, with_for_update=True)
        if user is None:
            raise not_found()
        if user.id == actor.id or user.role == Role.ADMIN:
            raise forbidden()
        role_changes = data.role is not None and data.role != user.role
        active_changes = data.active is not None and data.active != user.active
        if role_changes:
            used = await db.scalar(
                select(func.count())
                .select_from(IntakeRequest)
                .where(
                    or_(IntakeRequest.client_id == user.id, IntakeRequest.reviewer_id == user.id)
                )
            )
            if used:
                raise conflict("USER_IN_USE", "У пользователя есть заявки или назначения")
        if active_changes and not data.active and user.role == Role.REVIEWER:
            unfinished = await db.scalar(
                select(func.count())
                .select_from(IntakeRequest)
                .where(IntakeRequest.reviewer_id == user.id, IntakeRequest.status.not_in(FINAL))
            )
            if unfinished:
                raise conflict("USER_IN_USE", "У проверяющего есть незавершённые назначения")
        if role_changes or active_changes:
            if role_changes:
                user.role = data.role
                audit(db, actor.id, user.id, "USER_ROLE_CHANGED")
            if active_changes:
                user.active = data.active
                audit(db, actor.id, user.id, "USER_ACTIVATED" if data.active else "USER_DISABLED")
            user.session_version += 1
        result = schemas.User.model_validate(user)
    return result
