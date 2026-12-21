import pytest

from app.routers import categories

pytestmark = pytest.mark.anyio


async def test_crud_and_cache(world, running_app):
    admin, client = world.admin, world.client
    url = f"/categories/{world.category['id']}"

    assert (await client.get("/categories")).json()["total"] == 1
    assert await running_app.state.redis.get(categories.CACHE_KEY)

    updated = await admin.patch(url, json={"name": "  Аренда  ", "description": ""})
    assert updated.json()["name"] == "Аренда"
    assert (await client.get("/categories")).json()["items"][0]["name"] == "Аренда"

    assert (await admin.patch(url, json={"active": False})).json()["active"] is False
    assert (await client.get("/categories")).json()["items"] == []
    assert (await client.get(url)).status_code == 404
    assert (await admin.get(url)).status_code == 200
    assert (await admin.get("/categories?include_inactive=true")).json()["total"] == 1
    assert (await client.get("/categories?include_inactive=true")).status_code == 403

    assert (await admin.delete(url)).status_code == 204
    assert (await admin.get(url)).status_code == 404


@pytest.mark.parametrize("body", [{}, {"name": None}, {"active": "false"}, {"x": 1}])
async def test_invalid_patch(world, body):
    response = await world.admin.patch(f"/categories/{world.category['id']}", json=body)
    assert (response.status_code, response.json()["code"]) == (422, "VALIDATION_ERROR")


async def test_duplicate_in_use_and_permissions(world):
    duplicate = await world.admin.post("/categories", json={"name": "Договоры"})
    assert duplicate.status_code == 409
    await world.draft()
    used = await world.admin.delete(f"/categories/{world.category['id']}")
    assert (used.status_code, used.json()["code"]) == (409, "CATEGORY_IN_USE")
    assert (await world.client.post("/categories", json={"name": "Моя"})).status_code == 403
