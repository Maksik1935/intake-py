import secrets

import pytest
from sqlalchemy import func, select

from app.demo import ACCOUNTS, seed
from app.models import Category, UserAccount


@pytest.mark.anyio
async def test_demo_can_run_twice(running_app, make_actor):
    sessions = running_app.state.sessions
    passwords = {email: secrets.token_urlsafe(24) for email in ACCOUNTS}
    assert set(await seed(sessions, passwords)) == set(ACCOUNTS)
    assert await seed(sessions, passwords) == []
    async with sessions() as db:
        assert await db.scalar(select(func.count()).select_from(Category)) == 1
        assert await db.scalar(select(func.count()).select_from(UserAccount)) == 3

    for email, role in ACCOUNTS.items():
        guest = await make_actor(None)
        body = {"email": email, "password": passwords[email]}
        response = await guest.post("/auth/login", json=body)
        assert response.status_code == 200
        assert response.json()["role"] == role


@pytest.mark.anyio
async def test_demo_preserves_existing_account(running_app, make_actor):
    guest = await make_actor(None)
    existing = {"email": "reviewer@example.com", "password": secrets.token_urlsafe(24)}
    assert (await guest.post("/auth/register", json=existing)).status_code == 201
    sessions = running_app.state.sessions
    passwords = {email: secrets.token_urlsafe(24) for email in ACCOUNTS}
    with pytest.raises(ValueError, match="уже существует"):
        await seed(sessions, passwords)
    async with sessions() as db:
        assert await db.scalar(select(func.count()).select_from(UserAccount)) == 1
    assert (await guest.post("/auth/login", json=existing)).json()["role"] == "CLIENT"
