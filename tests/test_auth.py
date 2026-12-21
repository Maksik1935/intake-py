import pytest

from tests.conftest import Actor

pytestmark = pytest.mark.anyio


async def test_health_and_ready(make_actor):
    guest: Actor = await make_actor(None)
    assert (await guest.get("/health")).json() == {"status": "ok"}
    assert (await guest.get("/ready")).status_code == 200


async def test_registration_rules(make_actor):
    guest = await make_actor(None)
    body = {"email": "  User@Example.com ", "password": "correct horse battery"}
    created = await guest.post("/auth/register", json=body)
    assert created.status_code == 201
    assert created.json()["email"] == "user@example.com"
    assert set(created.json()) == {"id", "email", "role", "active"}
    duplicate = await guest.post("/auth/register", json=body | {"email": "user@example.com"})
    assert (duplicate.status_code, duplicate.json()["code"]) == (409, "EMAIL_TAKEN")
    escalation = await guest.post("/auth/register", json=body | {"role": "ADMIN"})
    assert escalation.status_code == 422
    short = await guest.post("/auth/register", json=body | {"password": "secret-123"})
    assert short.status_code == 422
    assert "secret-123" not in short.text


async def test_login_rotates_session_and_logout(make_actor):
    client = await make_actor("CLIENT")
    old_sid = client.http.cookies["sid"]
    again = await client.post("/auth/login", json=client.credentials)
    assert again.status_code == 200
    assert client.http.cookies["sid"] != old_sid
    wrong = await client.post("/auth/login", json=client.credentials | {"password": "x" * 20})
    assert wrong.status_code == 403  # токен после входа сменился
    await client.csrf()
    wrong = await client.post("/auth/login", json=client.credentials | {"password": "x" * 20})
    assert (wrong.status_code, wrong.json()["code"]) == (401, "INVALID_CREDENTIALS")
    assert (await client.post("/auth/logout")).status_code == 204
    assert (await client.get("/auth/me")).status_code == 401


async def test_expired_session(running_app, make_actor):
    client = await make_actor("CLIENT")
    await running_app.state.redis.delete(f"session:{client.http.cookies['sid']}")
    response = await client.get("/auth/me")
    assert (response.status_code, response.json()["code"]) == (401, "AUTH_REQUIRED")


@pytest.mark.parametrize(
    "headers",
    [{"X-CSRF-Token": "wrong"}, {"Origin": "http://evil.example"}],
    ids=["token", "origin"],
)
async def test_csrf_rejected(make_actor, headers):
    client = await make_actor("CLIENT")
    response = await client.post("/auth/logout", headers=headers)
    assert (response.status_code, response.json()["code"]) == (403, "CSRF_INVALID")


async def test_csrf_header_missing(make_actor):
    client = await make_actor("CLIENT")
    response = await client.http.post("/api/v1/auth/logout")
    assert response.status_code == 403


async def test_role_change_invalidates_sessions(make_actor):
    admin, user = await make_actor("ADMIN"), await make_actor("CLIENT")
    url = f"/users/{user.user['id']}"
    assert (await admin.patch(url, json={"role": "REVIEWER"})).status_code == 200
    assert (await user.get("/auth/me")).status_code == 401
    assert (await admin.patch(url, json={"role": "ADMIN"})).status_code == 422
    assert (await admin.patch(url, json={})).status_code == 422
    self_change = await admin.patch(f"/users/{admin.user['id']}", json={"active": False})
    assert self_change.status_code == 403
