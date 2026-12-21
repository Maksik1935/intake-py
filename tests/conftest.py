"""По умолчанию SQLite + fakeredis (без инфраструктуры).

Для настоящих PostgreSQL и Redis задайте TEST_DATABASE_URL (имя БД должно
заканчиваться на _test) и TEST_REDIS_URL (номер БД Redis не 0).
"""

import os
import secrets

import pytest
from asgi_lifespan import LifespanManager
from fakeredis import FakeAsyncRedis
from httpx import ASGITransport, AsyncClient
from redis.asyncio.connection import parse_url
from sqlalchemy import delete, make_url
from sqlalchemy.ext.asyncio import create_async_engine

from app.cli import create_admin
from app.main import app
from app.models import Base
from app.routers import categories
from app.schemas import Credentials

ORIGIN = "http://localhost:5173"
REAL_DB = os.environ.get("TEST_DATABASE_URL")
REAL_REDIS = os.environ.get("TEST_REDIS_URL")

if REAL_DB and not make_url(REAL_DB).database.endswith("_test"):
    raise RuntimeError("TEST_DATABASE_URL должен указывать на БД с суффиксом _test")
if REAL_REDIS and not parse_url(REAL_REDIS).get("db", 0):
    raise RuntimeError("TEST_REDIS_URL должен указывать на отдельную БД Redis, не 0")


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def running_app(tmp_path, monkeypatch):
    url = REAL_DB or f"sqlite+aiosqlite:///{tmp_path}/test.db"
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("PUBLIC_ORIGIN", ORIGIN)
    monkeypatch.setenv("REDIS_URL", REAL_REDIS or "redis://unused/15")
    engine = create_async_engine(url)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
        for table in reversed(Base.metadata.sorted_tables):
            await connection.execute(delete(table))
    async with LifespanManager(app):
        # У сессий случайные ключи и TTL. Справочник тоже изолируем без общей очистки.
        monkeypatch.setattr(categories, "CACHE_KEY", f"test:categories:{secrets.token_hex(16)}")
        if not REAL_REDIS:
            app.state.redis = FakeAsyncRedis(decode_responses=True)
        yield app
    await engine.dispose()


class Actor:
    """HTTP-клиент со своим cookie jar, сам подставляет CSRF."""

    def __init__(self, http: AsyncClient):
        self.http = http
        self.token = ""
        self.user: dict = {}

    async def csrf(self) -> None:
        response = await self.http.get("/api/v1/auth/csrf")
        assert response.status_code == 200
        self.token = response.json()["csrf_token"]

    async def request(self, method: str, path: str, **kwargs):
        headers = {"X-CSRF-Token": self.token} | kwargs.pop("headers", {})
        return await self.http.request(method, f"/api/v1{path}", headers=headers, **kwargs)

    async def get(self, path, **kwargs):
        return await self.request("GET", path, **kwargs)

    async def post(self, path, **kwargs):
        return await self.request("POST", path, **kwargs)

    async def patch(self, path, **kwargs):
        return await self.request("PATCH", path, **kwargs)

    async def delete(self, path, **kwargs):
        return await self.request("DELETE", path, **kwargs)


@pytest.fixture
async def make_actor(running_app):
    clients: list[AsyncClient] = []

    async def factory(role: str | None = "CLIENT", password: str | None = None) -> Actor:
        http = AsyncClient(
            transport=ASGITransport(app=running_app),
            base_url=ORIGIN,
            headers={"Origin": ORIGIN},
        )
        clients.append(http)
        actor = Actor(http)
        await actor.csrf()
        if role is None:
            return actor
        credentials = {
            "email": f"{role.lower()}-{secrets.token_hex(6)}@example.com",
            "password": password or secrets.token_urlsafe(24),
        }
        if role == "ADMIN":
            await create_admin(running_app.state.sessions, Credentials(**credentials))
        else:
            created = await actor.post("/auth/register", json=credentials)
            assert created.status_code == 201, created.text
            if role == "REVIEWER":
                admin = await factory("ADMIN")
                changed = await admin.patch(
                    f"/users/{created.json()['id']}", json={"role": "REVIEWER"}
                )
                assert changed.status_code == 200, changed.text
        response = await actor.post("/auth/login", json=credentials)
        assert response.status_code == 200, response.text
        actor.user = response.json()
        actor.credentials = credentials
        await actor.csrf()
        return actor

    yield factory
    for http in clients:
        await http.aclose()


class World:
    def __init__(self, admin: Actor, client: Actor, reviewer: Actor, category: dict):
        self.admin, self.client, self.reviewer = admin, client, reviewer
        self.category = category

    async def draft(self, owner: Actor | None = None, **extra) -> dict:
        body = {
            "category_id": self.category["id"],
            "title": "Проверка договора",
            "description": "Проверьте условия расторжения договора.",
        } | extra
        response = await (owner or self.client).post("/requests", json=body)
        assert response.status_code == 201, response.text
        return response.json()


@pytest.fixture
async def world(make_actor):
    admin = await make_actor("ADMIN")
    client = await make_actor("CLIENT")
    reviewer = await make_actor("REVIEWER")
    response = await admin.post("/categories", json={"name": "Договоры"})
    assert response.status_code == 201, response.text
    return World(admin, client, reviewer, response.json())
