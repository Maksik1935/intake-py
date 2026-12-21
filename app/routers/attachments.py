import re
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, File, Response, UploadFile
from sqlalchemy import func, select

from app import schemas
from app.access import visible_request
from app.common import audit
from app.db import Db
from app.deps import ClientWrite, Principal, reader
from app.errors import AppError, conflict, errors, invalid, not_found
from app.models import EDITABLE, MAX_ATTACHMENT_SIZE, Attachment, Role, utcnow

router = APIRouter(prefix="/requests/{request_id}/attachments", tags=["attachments"])
FileReader = Depends(reader(Role.CLIENT, Role.REVIEWER))
MAX_FILES = 5

# расширение -> (MIME, сигнатура). Это базовая фильтрация, не антивирус.
TYPES = {
    "pdf": ("application/pdf", b"%PDF-"),
    "png": ("image/png", b"\x89PNG\r\n\x1a\n"),
    "jpg": ("image/jpeg", b"\xff\xd8\xff"),
    "jpeg": ("image/jpeg", b"\xff\xd8\xff"),
}
RISKY = set(TYPES) | {
    "bat",
    "cmd",
    "com",
    "exe",
    "hta",
    "htm",
    "html",
    "js",
    "php",
    "scr",
    "sh",
    "svg",
    "vbs",
}
# Управляющие символы и переключатели направления текста.
INVISIBLE = re.compile(r"[\x00-\x1f\x7f-\x9f​-‏‪-‮⁦-⁩]")


def check_file(raw_name: str, media_type: str | None, content: bytes) -> tuple[str, str]:
    if not content:
        raise invalid("file", "Файл пуст")
    if len(content) > MAX_ATTACHMENT_SIZE:
        raise AppError(413, "FILE_TOO_LARGE", "Файл превышает 5 МБ")
    name = INVISIBLE.sub("", raw_name.replace("\\", "/").rsplit("/", 1)[-1]).strip(" .")
    parts = name.split(".")
    if not name or len(name) > 150:
        raise invalid("file", "Имя файла должно быть от 1 до 150 символов")
    expected = TYPES.get(parts[-1].lower()) if len(parts) > 1 else None
    if (
        expected is None
        or any(p.lower() in RISKY for p in parts[1:-1])
        or media_type != expected[0]
        or not content.startswith(expected[1])
    ):
        raise AppError(415, "UNSUPPORTED_FILE", "Допустимы только PDF, PNG и JPEG")
    return name, expected[0]


@router.get(
    "",
    response_model=list[schemas.Attachment],
    operation_id="listAttachments",
    summary="Получить список документов",
    responses=errors(401, 403, 404, 422, 503),
)
async def list_attachments(request_id: UUID, db: Db, actor: Principal = FileReader):
    """Владелец и назначенный проверяющий видят имена, типы и размеры файлов. Содержимое
    скачивается отдельно."""
    await visible_request(db, actor, request_id)
    rows = await db.scalars(
        select(Attachment)
        .where(Attachment.request_id == request_id)
        .order_by(Attachment.created_at, Attachment.id)
    )
    return rows.all()


@router.post(
    "",
    response_model=schemas.Attachment,
    status_code=201,
    operation_id="uploadAttachment",
    summary="Прикрепить документ",
    responses=errors(401, 403, 404, 409, 413, 415, 422, 503),
)
async def upload_attachment(
    request_id: UUID, actor: ClientWrite, db: Db, file: UploadFile = File()
):
    # Сначала доступ, потом чтение файла без блокировки, потом повторная проверка под блокировкой.
    """Клиент может добавить до пяти файлов в черновик или заявку на уточнении. Разрешены PDF,
    PNG и JPEG до 5 МиБ каждый."""
    async with db.begin():
        await visible_request(db, actor, request_id)
    content = await file.read(MAX_ATTACHMENT_SIZE + 1)
    name, media_type = check_file(file.filename or "", file.content_type, content)
    async with db.begin():
        row = await visible_request(db, actor, request_id, lock=True)
        if row.status not in EDITABLE:
            raise conflict("INVALID_TRANSITION")
        count = await db.scalar(
            select(func.count()).select_from(Attachment).where(Attachment.request_id == row.id)
        )
        if count >= MAX_FILES:
            raise conflict("ATTACHMENT_LIMIT", "Не больше пяти файлов на заявку")
        attachment = Attachment(
            request_id=row.id,
            filename=name,
            media_type=media_type,
            size=len(content),
            content=content,
        )
        db.add(attachment)
        row.updated_at = utcnow()
        await db.flush()
        audit(db, actor.id, row.id, "ATTACHMENT_UPLOADED")
        result = schemas.Attachment.model_validate(attachment)
    return result


@router.get(
    "/{attachment_id}",
    operation_id="downloadAttachment",
    response_class=Response,
    responses={
        **errors(401, 403, 404, 422, 503),
        200: {
            "content": {
                "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
            }
        },
    },
    summary="Скачать документ",
)
async def download_attachment(
    request_id: UUID, attachment_id: UUID, db: Db, actor: Principal = FileReader
):
    """Скачать документ могут владелец и назначенный проверяющий. Ответ содержит байты файла."""
    await visible_request(db, actor, request_id)
    found = (
        await db.execute(
            select(Attachment.filename, Attachment.content).where(
                Attachment.id == attachment_id, Attachment.request_id == request_id
            )
        )
    ).first()
    if found is None:
        raise not_found()
    return Response(
        found.content,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(found.filename, safe='')}",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.delete(
    "/{attachment_id}",
    status_code=204,
    operation_id="deleteAttachment",
    summary="Удалить документ",
    responses=errors(401, 403, 404, 409, 422, 503),
)
async def delete_attachment(request_id: UUID, attachment_id: UUID, actor: ClientWrite, db: Db):
    """Владелец может удалить файл из черновика или возвращённой на уточнение заявки."""
    async with db.begin():
        row = await visible_request(db, actor, request_id, lock=True)
        attachment = await db.scalar(
            select(Attachment).where(
                Attachment.id == attachment_id, Attachment.request_id == row.id
            )
        )
        if attachment is None:
            raise not_found()
        if row.status not in EDITABLE:
            raise conflict("INVALID_TRANSITION")
        await db.delete(attachment)
        row.updated_at = utcnow()
        audit(db, actor.id, row.id, "ATTACHMENT_DELETED")
    return Response(status_code=204)
