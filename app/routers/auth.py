from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app import schemas
from app.common import audit
from app.db import Db
from app.deps import AnyUser, AnyWrite, SessionId, anonymous_csrf, load_principal
from app.errors import AppError, conflict, errors
from app.models import UserAccount
from app.security import (
    COOKIE,
    DUMMY_HASH,
    SESSION_TTL,
    create_session,
    hash_password,
    read_session,
    session_key,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def set_cookie(request: Request, response: Response, sid: str, max_age: int = SESSION_TTL) -> None:
    response.set_cookie(
        COOKIE,
        sid,
        max_age=max_age,
        path="/",
        httponly=True,
        samesite="lax",
        secure=request.app.state.settings.cookie_secure,
    )


@router.get(
    "/csrf",
    response_model=schemas.Csrf,
    operation_id="csrf",
    summary="Получить CSRF-токен",
    responses=errors(503),
)
async def csrf(request: Request, response: Response, sid: SessionId):
    """Создаёт гостевую сессию при первом запросе. После входа запросите токен повторно."""
    redis = request.app.state.redis
    session = await read_session(redis, sid)
    if session and (not session["user_id"] or await load_principal(request, session)):
        ttl = await redis.ttl(session_key(sid))
        if ttl > 0:
            set_cookie(request, response, sid, ttl)
            return schemas.Csrf(csrf_token=session["csrf"])
    sid, token = await create_session(redis)
    set_cookie(request, response, sid)
    return schemas.Csrf(csrf_token=token)


@router.post(
    "/register",
    response_model=schemas.User,
    status_code=201,
    operation_id="register",
    dependencies=[Depends(anonymous_csrf)],
    summary="Зарегистрировать клиента",
    responses=errors(403, 409, 422, 503),
)
async def register(data: schemas.Credentials, db: Db):
    """Создаёт аккаунт клиента. Для начала работы вызовите login. Повторный email даёт 409."""
    password_hash = await hash_password(data.password.get_secret_value())
    try:
        async with db.begin():
            user = UserAccount(email=data.email, password_hash=password_hash)
            db.add(user)
            await db.flush()
            audit(db, user.id, user.id, "USER_REGISTERED")
            result = schemas.User.model_validate(user)
    except IntegrityError as exc:
        # asyncpg называет ограничение, SQLite — столбец.
        if "uq_user_email" in str(exc.orig) or "user_account.email" in str(exc.orig):
            raise conflict("EMAIL_TAKEN", "Этот email уже зарегистрирован") from exc
        raise
    return result


@router.post(
    "/login",
    response_model=schemas.User,
    operation_id="login",
    dependencies=[Depends(anonymous_csrf)],
    summary="Войти",
    responses=errors(401, 403, 422, 503),
)
async def login(
    data: schemas.Credentials, request: Request, response: Response, db: Db, sid: SessionId
):
    """Заменяет гостевую сессию пользовательской. Получите новый CSRF-токен для следующих
    изменений."""
    # Вернуть соединение в пул до ожидания Argon2 и Redis.
    async with db.begin():
        user = await db.scalar(select(UserAccount).where(UserAccount.email == data.email))
    valid = await verify_password(
        data.password.get_secret_value(), user.password_hash if user else DUMMY_HASH
    )
    if not (user and valid and user.active):
        raise AppError(401, "INVALID_CREDENTIALS", "Неверный email или пароль")
    redis = request.app.state.redis
    await redis.delete(session_key(sid))
    new_sid, _ = await create_session(redis, user.id, user.session_version)
    set_cookie(request, response, new_sid)
    return user


@router.post(
    "/logout",
    status_code=204,
    operation_id="logout",
    summary="Выйти",
    responses=errors(401, 403, 422, 503),
)
async def logout(request: Request, sid: SessionId, _: AnyWrite):
    """Завершает текущую сессию и удаляет cookie браузера."""
    await request.app.state.redis.delete(session_key(sid))
    response = Response(status_code=204)
    response.delete_cookie(
        COOKIE,
        path="/",
        httponly=True,
        samesite="lax",
        secure=request.app.state.settings.cookie_secure,
    )
    return response


@router.get(
    "/me",
    response_model=schemas.User,
    operation_id="me",
    summary="Получить свой профиль",
    responses=errors(401, 503),
)
async def me(principal: AnyUser):
    """Возвращает идентификатор, email, роль и признак активности текущего пользователя."""
    return principal
