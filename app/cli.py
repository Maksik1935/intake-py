import asyncio
import getpass
import sys

from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.common import audit
from app.config import Settings
from app.db import make_engine
from app.models import Role, UserAccount
from app.schemas import Credentials
from app.security import hash_password


async def create_admin(sessions, data: Credentials) -> None:
    password_hash = await hash_password(data.password.get_secret_value())
    async with sessions() as db, db.begin():
        user = UserAccount(email=data.email, password_hash=password_hash, role=Role.ADMIN)
        db.add(user)
        await db.flush()
        audit(db, None, user.id, "ADMIN_CREATED")


async def run(data: Credentials) -> None:
    engine = make_engine(Settings())
    try:
        await create_admin(async_sessionmaker(engine), data)
    finally:
        await engine.dispose()


def main() -> None:
    if sys.argv[1:] != ["create-admin"]:
        sys.exit("Использование: python -m app.cli create-admin")
    email = input("Email: ")
    password = getpass.getpass("Пароль (12–128 символов): ")
    if password != getpass.getpass("Повторите пароль: "):
        sys.exit("Пароли не совпадают")
    try:
        data = Credentials(email=email, password=password)
    except ValidationError as exc:
        sys.exit("\n".join(f"{e['loc'][0]}: {e['msg']}" for e in exc.errors()))
    try:
        asyncio.run(run(data))
    except IntegrityError:
        sys.exit("Этот email уже занят")
    print("Администратор создан")


if __name__ == "__main__":
    main()
