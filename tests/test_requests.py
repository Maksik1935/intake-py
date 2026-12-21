import asyncio

import pytest

from tests.conftest import REAL_DB

pytestmark = pytest.mark.anyio


async def test_full_workflow(world):
    admin, client, reviewer = world.admin, world.client, world.reviewer
    item = await world.draft()
    url = f"/requests/{item['id']}"

    assert (await reviewer.get(url)).status_code == 404
    assert (await client.post(f"{url}/submit")).json()["status"] == "SUBMITTED"
    assert (await client.patch(url, json={"title": "Другое"})).status_code == 409
    assigned = await admin.post(f"{url}/assign", json={"reviewer_id": reviewer.user["id"]})
    assert assigned.status_code == 200, assigned.text
    assert (await reviewer.post(f"{url}/start-review")).json()["status"] == "IN_REVIEW"

    note = await reviewer.post(f"{url}/comments", json={"body": "Служебное", "internal": True})
    assert note.status_code == 201
    back = await reviewer.post(f"{url}/request-changes", json={"reason": "Уточните дату"})
    assert back.json()["status"] == "CHANGES_REQUESTED"

    visible = (await client.get(f"{url}/comments")).json()
    assert visible["total"] == 1
    assert visible["items"][0]["body"] == "Уточните дату"
    assert (await reviewer.get(f"{url}/comments")).json()["total"] == 2
    forbidden = await client.post(f"{url}/comments", json={"body": "x", "internal": True})
    assert forbidden.status_code == 403
    assert (await admin.post(f"{url}/comments", json={"body": "x"})).status_code == 403

    assert (await client.patch(url, json={"title": "Исправлено"})).status_code == 200
    resent = (await client.post(f"{url}/submit")).json()
    assert resent["reviewer_id"] == reviewer.user["id"]
    await reviewer.post(f"{url}/start-review")
    assert (await reviewer.post(f"{url}/complete")).json()["status"] == "COMPLETED"
    assert (await client.post(f"{url}/comments", json={"body": "ещё"})).status_code == 409
    assert (await client.delete(url)).status_code == 409

    events = (await admin.get(f"/audit-events?target_id={item['id']}")).json()
    actions = [e["action"] for e in events["items"]]
    assert actions[0] == "REQUEST_COMPLETED"
    assert actions.count("REQUEST_SUBMITTED") == 2
    assert actions.count("REVIEW_STARTED") == 2


async def test_submit_with_edits_is_atomic(world):
    draft = await world.draft()
    url = f"/requests/{draft['id']}"
    edits = {"title": "Новая тема", "description": "Коротко"}
    assert (await world.client.post(f"{url}/submit", json=edits)).status_code == 409
    assert (await world.client.get(url)).json() == draft

    edits["description"] = "Исправленное описание договора"
    sent = await world.client.post(f"{url}/submit", json=edits)
    assert sent.status_code == 200
    saved = (await world.client.get(url)).json()
    assert saved["status"] == "SUBMITTED"
    assert saved["title"] == edits["title"]
    assert saved["description"] == edits["description"]


async def test_reassign_during_review(world, make_actor):
    draft = await world.draft()
    url = f"/requests/{draft['id']}"
    old, new = world.reviewer, await make_actor("REVIEWER")
    await world.client.post(f"{url}/submit")
    await world.admin.post(f"{url}/assign", json={"reviewer_id": old.user["id"]})
    assert (await old.post(f"{url}/start-review")).status_code == 200
    reassigned = await world.admin.post(f"{url}/assign", json={"reviewer_id": new.user["id"]})
    assert reassigned.json()["status"] == "IN_REVIEW"
    assert (await old.get(url)).status_code == 404
    assert (await new.post(f"{url}/complete")).status_code == 200
    closed = await world.admin.post(f"{url}/assign", json={"reviewer_id": old.user["id"]})
    assert closed.status_code == 409


async def test_reject_requires_reason(world):
    item = await world.draft()
    url = f"/requests/{item['id']}"
    await world.client.post(f"{url}/submit")
    await world.admin.post(f"{url}/assign", json={"reviewer_id": world.reviewer.user["id"]})
    await world.reviewer.post(f"{url}/start-review")
    assert (await world.reviewer.post(f"{url}/reject", json={"reason": " "})).status_code == 422
    rejected = await world.reviewer.post(f"{url}/reject", json={"reason": "Не по адресу"})
    assert rejected.json()["status"] == "REJECTED"


async def test_isolation_filters_and_dashboard(world, make_actor):
    item = await world.draft()
    other = await make_actor("CLIENT")
    url = f"/requests/{item['id']}"
    for response in (
        await other.get(url),
        await other.patch(url, json={"title": "Чужое"}),
        await other.delete(url),
        await other.get(f"{url}/comments"),
        await other.get(f"{url}/attachments"),
        await world.reviewer.get(url),
    ):
        assert response.status_code == 404
    assert (await other.get("/requests")).json()["total"] == 0
    assert (await other.get("/dashboard")).json()["DRAFT"] == 0
    assert (await world.client.get("/dashboard")).json()["DRAFT"] == 1
    assert (await world.client.get("/requests?status=DRAFT&limit=1")).json()["total"] == 1
    assert (await world.client.get("/requests?status=COMPLETED")).json()["total"] == 0
    assert (await world.client.delete(url)).status_code == 204
    assert (await world.client.get(url)).status_code == 404


async def test_incomplete_draft_and_forbidden_fields(world):
    item = await world.draft(description="")
    response = await world.client.post(f"/requests/{item['id']}/submit")
    assert (response.status_code, response.json()["code"]) == (409, "INCOMPLETE_DRAFT")
    injected = await world.client.patch(f"/requests/{item['id']}", json={"status": "COMPLETED"})
    assert injected.status_code == 422


async def test_reviewer_with_assignment_cannot_be_disabled(world):
    item = await world.draft()
    await world.client.post(f"/requests/{item['id']}/submit")
    await world.admin.post(
        f"/requests/{item['id']}/assign", json={"reviewer_id": world.reviewer.user["id"]}
    )
    url = f"/users/{world.reviewer.user['id']}"
    assert (await world.admin.patch(url, json={"active": False})).status_code == 409


async def test_concurrent_start_review(world):
    """На SQLite проверяет лишь результат; настоящую блокировку строки — на PostgreSQL."""
    item = await world.draft()
    url = f"/requests/{item['id']}"
    await world.client.post(f"{url}/submit")
    await world.admin.post(f"{url}/assign", json={"reviewer_id": world.reviewer.user["id"]})
    if not REAL_DB:
        pytest.skip("SELECT FOR UPDATE есть только в PostgreSQL")
    results = await asyncio.gather(
        world.reviewer.post(f"{url}/start-review"),
        world.reviewer.post(f"{url}/start-review"),
    )
    assert sorted(r.status_code for r in results) == [200, 409]
