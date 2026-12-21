from datetime import timedelta
from uuid import UUID

import pytest
from sqlalchemy import func, select, update

from app.models import Attachment, AuditEvent, IntakeRequest, utcnow
from app.worker import cleanup_once

pytestmark = pytest.mark.anyio

PDF = b"%PDF-1.7 test"


def upload(name="doc.pdf", content=PDF, mime="application/pdf"):
    return {"file": (name, content, mime)}


async def test_upload_download_delete(world):
    item = await world.draft()
    url = f"/requests/{item['id']}/attachments"
    created = await world.client.post(url, files=upload("../Договор.pdf"))
    assert created.status_code == 201, created.text
    assert created.json()["filename"] == "Договор.pdf"
    file_url = f"{url}/{created.json()['id']}"

    download = await world.client.get(file_url)
    assert download.content == PDF
    assert download.headers["content-type"] == "application/octet-stream"
    assert download.headers["content-disposition"].startswith("attachment;")
    assert download.headers["x-content-type-options"] == "nosniff"
    assert (await world.admin.get(url)).status_code == 403
    assert (await world.admin.get(file_url)).status_code == 403

    other = await world.draft()
    wrong = await world.client.get(f"/requests/{other['id']}/attachments/{created.json()['id']}")
    assert wrong.status_code == 404
    assert (await world.client.delete(file_url)).status_code == 204
    assert (await world.client.get(url)).json() == []


@pytest.mark.parametrize(
    ("files", "status"),
    [
        (upload(content=b""), 422),
        (upload(content=b"%PDF-" + b"0" * (5 * 1024 * 1024)), 413),
        (upload("run.exe"), 415),
        (upload("page.html.pdf"), 415),
        (upload(content=b"<html>"), 415),
        (upload(mime="image/png"), 415),
    ],
    ids=["empty", "large", "extension", "double", "signature", "mime"],
)
async def test_rejected_files(world, files, status):
    item = await world.draft()
    response = await world.client.post(f"/requests/{item['id']}/attachments", files=files)
    assert response.status_code == status, response.text


async def test_limit_and_locked_after_submit(world):
    item = await world.draft()
    url = f"/requests/{item['id']}/attachments"
    for _ in range(5):
        assert (await world.client.post(url, files=upload())).status_code == 201
    assert (await world.client.post(url, files=upload())).status_code == 409
    await world.client.post(f"/requests/{item['id']}/submit")
    assert (await world.client.post(url, files=upload())).status_code == 409


async def test_cleanup_only_stale_drafts(world, running_app):
    now = utcnow()
    sessions = running_app.state.sessions
    ages = {"old": 8, "border": 7, "fresh": 1, "sent": 30}
    ids = {}
    for name in ages:
        ids[name] = (await world.draft())["id"]
    await world.client.post(f"/requests/{ids['old']}/attachments", files=upload())
    await world.client.post(f"/requests/{ids['sent']}/submit")
    async with sessions() as db, db.begin():
        for name, days in ages.items():
            await db.execute(
                update(IntakeRequest)
                .where(IntakeRequest.id == UUID(ids[name]))
                .values(updated_at=now - timedelta(days=days))
            )

    assert await cleanup_once(sessions, now) == 1
    assert await cleanup_once(sessions, now) == 0
    async with sessions() as db:
        left = {str(i) for i in await db.scalars(select(IntakeRequest.id))}
        assert left == {ids["border"], ids["fresh"], ids["sent"]}
        assert await db.scalar(select(func.count()).select_from(Attachment)) == 0
        expired = select(func.count()).where(AuditEvent.action == "DRAFT_EXPIRED")
        assert await db.scalar(expired) == 1
