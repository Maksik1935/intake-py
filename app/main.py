import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.openapi.utils import get_openapi
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.config import Settings
from app.db import make_engine
from app.errors import install_handlers, reply
from app.routers import attachments, auth, categories, comments, requests, system, users


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = Settings()
    engine = make_engine(settings)
    cache = Redis.from_url(
        settings.redis_url, decode_responses=True, socket_connect_timeout=2, socket_timeout=2
    )
    app.state.settings = settings
    app.state.sessions = async_sessionmaker(engine, expire_on_commit=False)
    app.state.redis = cache
    try:
        yield
    finally:
        await cache.aclose()
        await engine.dispose()


app = FastAPI(
    title="Secure Intake",
    version="0.1.0",
    description=(
        "Заявки, документы и переписка. Для входа из Swagger вызовите GET "
        "`/api/v1/auth/csrf` и скопируйте `csrf_token` в заголовок `X-CSRF-Token` "
        "операции login. После входа получите новый токен для запросов на изменение. "
        "Браузер отправляет cookie автоматически. Сессия действует 30 минут."
    ),
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
    redoc_url=None,
    lifespan=lifespan,
)
install_handlers(app)

for module in (system, auth, users, categories, requests, comments, attachments):
    app.include_router(module.router, prefix="/api/v1")


@app.middleware("http")
async def no_store(request: Request, call_next):
    try:
        response = await call_next(request)
    except Exception as exc:  # traceback остаётся в логе, клиенту — общий ответ
        logging.getLogger("intake").error("Unhandled error", exc_info=exc)
        response = reply(500, "INTERNAL_ERROR", "Внутренняя ошибка")
    if request.url.path.startswith("/api/v1/"):
        response.headers["Cache-Control"] = "no-store"
    return response


def openapi() -> dict:
    """Заголовок CSRF обязателен по контракту, хотя отсутствие даёт 403, а не 422."""
    if app.openapi_schema:
        return app.openapi_schema
    schema = get_openapi(
        title=app.title, version=app.version, description=app.description, routes=app.routes
    )
    for path in schema["paths"].values():
        for operation in path.values():
            for parameter in operation.get("parameters", []):
                if parameter["name"] == "X-CSRF-Token":
                    parameter["required"] = True
                    parameter["schema"] = {"type": "string"}
    app.openapi_schema = schema
    return schema


app.openapi = openapi
