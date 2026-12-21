from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL, make_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[1] / ".env", extra="ignore"
    )

    database_url: str | None = None  # полный URL, имеет приоритет над db_* (нужен тестам)
    db_host: str = "127.0.0.1"
    db_port: int = 55432
    db_name: str = "intake"
    postgres_password: SecretStr | None = None
    postgres_password_file: Path | None = None
    redis_url: str = "redis://127.0.0.1:56379/0"
    public_origin: str = "http://localhost:5173"
    cookie_secure: bool = False

    def db_url(self) -> URL:
        if self.database_url:
            return make_url(self.database_url)
        if self.postgres_password_file is not None:
            password = self.postgres_password_file.read_text().strip()
        elif self.postgres_password is not None:
            password = self.postgres_password.get_secret_value()
        else:
            raise RuntimeError("Database password is missing")
        return URL.create(
            "postgresql+asyncpg",
            username="intake",
            password=password,
            host=self.db_host,
            port=self.db_port,
            database=self.db_name,
        )
