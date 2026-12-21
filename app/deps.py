import secrets
from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Header, Query, Request
from fastapi.security import APIKeyCookie

from app.errors import AppError, auth_required, forbidden
from app.models import Role, UserAccount
from app.security import COOKIE, read_session

session_cookie = APIKeyCookie(name=COOKIE, scheme_name="session", auto_error=False)
SessionId = Annotated[str | None, Depends(session_cookie)]
CsrfHeader = Annotated[str | None, Header(alias="X-CSRF-Token")]


@dataclass(frozen=True)
class Principal:
    id: UUID
    email: str
    role: Role
    active: bool = True


async def load_principal(request: Request, session: dict | None) -> Principal | None:
    if not session or not session["user_id"]:
        return None
    # Отдельная короткая сессия: рабочая Db не должна начать транзакцию раньше сервиса.
    async with request.app.state.sessions() as db:
        user = await db.get(UserAccount, UUID(session["user_id"]))
        if user is None or not user.active or user.session_version != session["version"]:
            return None
        return Principal(user.id, user.email, Role(user.role))


def check_csrf(request: Request, session: dict | None, header: str | None) -> None:
    origin = request.app.state.settings.public_origin
    if (
        session is None
        or header is None
        or request.headers.get("origin") != origin
        or not secrets.compare_digest(header.encode(), session["csrf"].encode())
    ):
        raise AppError(403, "CSRF_INVALID", "Обновите страницу и повторите действие")


def reader(*roles: Role):
    """Вошедший пользователь с одной из ролей (без ролей — любой)."""

    async def dependency(request: Request, sid: SessionId) -> Principal:
        session = await read_session(request.app.state.redis, sid)
        principal = await load_principal(request, session)
        if principal is None:
            raise auth_required()
        if roles and principal.role not in roles:
            raise forbidden()
        return principal

    return dependency


def writer(*roles: Role):
    """То же, что reader, плюс проверка CSRF. Порядок ответов: 401, 403 роль, 403 CSRF."""
    authorize = reader(*roles)

    async def dependency(
        request: Request, sid: SessionId, x_csrf_token: CsrfHeader = None
    ) -> Principal:
        principal = await authorize(request, sid)
        session = await read_session(request.app.state.redis, sid)
        check_csrf(request, session, x_csrf_token)
        return principal

    return dependency


async def anonymous_csrf(request: Request, sid: SessionId, x_csrf_token: CsrfHeader = None):
    session = await read_session(request.app.state.redis, sid)
    check_csrf(request, session, x_csrf_token)


@dataclass
class Paging:
    limit: Annotated[int, Query(ge=1, le=100)] = 20
    offset: Annotated[int, Query(ge=0)] = 0


Pages = Annotated[Paging, Depends()]
AnyUser = Annotated[Principal, Depends(reader())]
Admin = Annotated[Principal, Depends(reader(Role.ADMIN))]
AdminWrite = Annotated[Principal, Depends(writer(Role.ADMIN))]
ClientWrite = Annotated[Principal, Depends(writer(Role.CLIENT))]
ReviewerWrite = Annotated[Principal, Depends(writer(Role.REVIEWER))]
AnyWrite = Annotated[Principal, Depends(writer())]
