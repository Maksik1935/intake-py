import asyncio
import logging
import sys
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.common import audit
from app.config import Settings
from app.db import make_engine
from app.models import IntakeRequest, Status, utcnow

log = logging.getLogger("intake.worker")
DRAFT_TTL = timedelta(days=7)
BATCH = 100
INTERVAL = 3600


async def cleanup_once(sessions: async_sessionmaker, now: datetime) -> int:
    removed = 0
    while True:
        async with sessions() as db, db.begin():
            rows = (
                await db.scalars(
                    select(IntakeRequest)
                    .where(
                        IntakeRequest.status == Status.DRAFT,
                        IntakeRequest.updated_at < now - DRAFT_TTL,
                    )
                    .order_by(IntakeRequest.updated_at, IntakeRequest.id)
                    .limit(BATCH)
                    .with_for_update(skip_locked=True)
                )
            ).all()
            for row in rows:
                audit(db, None, row.id, "DRAFT_EXPIRED")
                await db.delete(row)  # вложения и комментарии удалит ON DELETE CASCADE
        removed += len(rows)
        if len(rows) < BATCH:
            return removed


async def main(once: bool) -> None:
    engine = make_engine(Settings())
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    delay = 5
    try:
        while True:
            try:
                log.info("expired drafts removed: %d", await cleanup_once(sessions, utcnow()))
                pause, delay = INTERVAL, 5
            except Exception as exc:
                # Без текста исключения: в нём могут быть параметры запроса.
                log.error("cleanup failed: %s", type(exc).__name__)
                if once:
                    raise SystemExit(1) from None
                pause, delay = delay, min(delay * 2, 300)
            if once:
                return
            await asyncio.sleep(pause)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    asyncio.run(main("--once" in sys.argv[1:]))
