"""Подготовка учётных записей для демонстрационного стенда."""

import asyncio
import sys

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.common import audit
from app.config import Settings
from app.db import make_engine
from app.models import Category, Role, UserAccount
from app.security import hash_password, verify_password

ACCOUNTS = {
    "admin@example.com": Role.ADMIN,
    "reviewer@example.com": Role.REVIEWER,
    "client@example.com": Role.CLIENT,
}


async def seed(sessions: async_sessionmaker, passwords: dict[str, str]) -> list[str]:
    if passwords.keys() != ACCOUNTS.keys() or any(len(p) < 24 for p in passwords.values()):
        raise ValueError("Проверьте файл с паролями стенда.")

    created = []
    async with sessions() as db, db.begin():
        for email, role in ACCOUNTS.items():
            user = await db.scalar(select(UserAccount).where(UserAccount.email == email))
            if user is not None:
                if not await verify_password(passwords[email], user.password_hash):
                    raise ValueError(f"{email} уже существует с другим паролем. Изменений нет.")
                if user.role != role or not user.active:
                    print(
                        f"{email} отключён или сменил роль. Настройки сохранены.",
                        file=sys.stderr,
                    )
                continue
            user = UserAccount(
                email=email, role=role, password_hash=await hash_password(passwords[email])
            )
            db.add(user)
            await db.flush()
            audit(db, None, user.id, "DEMO_USER_CREATED")
            created.append(email)

        if await db.scalar(select(Category.id).limit(1)) is None:
            category = Category(name="Проверка документов")
            db.add(category)
            await db.flush()
            audit(db, None, category.id, "CATEGORY_CREATED")
    return created


async def main() -> None:
    passwords = dict(line.split() for line in sys.stdin if line.strip())
    engine = make_engine(Settings())
    try:
        created = await seed(async_sessionmaker(engine), passwords)
        if created:
            print("Созданы учётные записи:", ", ".join(created))
    finally:
        await engine.dispose()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except ValueError as exc:
        sys.exit(str(exc))
