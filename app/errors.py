import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from redis.exceptions import RedisError
from sqlalchemy.exc import InterfaceError, OperationalError
from starlette.exceptions import HTTPException

from app.schemas import Error, FieldError

log = logging.getLogger("intake")


def errors(*codes: int) -> dict:
    """Ответы с единым телом ошибки для документации маршрута."""
    return {code: {"model": Error} for code in codes}


class AppError(Exception):
    def __init__(
        self, status: int, code: str, message: str, fields: list[FieldError] | None = None
    ) -> None:
        super().__init__(code)
        self.status, self.code, self.message, self.fields = status, code, message, fields


def auth_required() -> AppError:
    return AppError(401, "AUTH_REQUIRED", "Требуется вход")


def forbidden() -> AppError:
    return AppError(403, "FORBIDDEN", "Действие недоступно для вашей роли")


def not_found() -> AppError:
    return AppError(404, "NOT_FOUND", "Запись не найдена")


def conflict(code: str, message: str = "Действие недоступно в текущем состоянии") -> AppError:
    return AppError(409, code, message)


def invalid(field: str, message: str) -> AppError:
    return AppError(
        422, "VALIDATION_ERROR", "Проверьте поля формы", [FieldError(field=field, message=message)]
    )


def reply(status: int, code: str, message: str, fields=None, headers=None) -> JSONResponse:
    body = Error(code=code, message=message, fields=fields)
    return JSONResponse(body.model_dump(exclude_none=True), status, headers=headers)


def install_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def app_error(_: Request, exc: AppError):
        return reply(exc.status, exc.code, exc.message, exc.fields)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError):
        # Только путь и сообщение: input и ctx могут содержать пароль.
        fields = [
            FieldError(
                field=".".join(str(p) for p in e["loc"][1:])[:200] or str(e["loc"][0]),
                message=e["msg"][:500],
            )
            for e in exc.errors()
        ]
        return reply(422, "VALIDATION_ERROR", "Проверьте поля формы", fields)

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException):
        code = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}.get(exc.status_code, "HTTP_ERROR")
        return reply(exc.status_code, code, str(exc.detail), headers=exc.headers)

    async def unavailable(_: Request, exc: Exception):
        log.error("Dependency unavailable: %s", type(exc).__name__)
        return reply(503, "DEPENDENCY_UNAVAILABLE", "Сервис временно недоступен")

    for kind in (RedisError, OperationalError, InterfaceError, OSError):
        app.add_exception_handler(kind, unavailable)
