# Разработка и тесты

[Запуск собранного приложения](../README.md) · [Стенд на VPS](deploy.md) · [OpenAPI](openapi.json)

## Локальная среда

Для запуска из исходников нужны Git, [uv](https://docs.astral.sh/uv/getting-started/installation/), Node.js 22.12+ с npm, Docker Compose и OpenSSL. Команды рассчитаны на Bash. Откройте корень проекта.

```bash
uv sync --locked
if [ ! -e .env ]; then
  (umask 077; printf 'POSTGRES_PASSWORD=%s\n' "$(openssl rand -hex 24)" > .env)
fi
docker compose -p intake-dev -f compose.dev.yaml up -d --wait
uv run alembic upgrade head
```

PostgreSQL слушает `127.0.0.1:55432`, Redis — `127.0.0.1:56379`. Файл `.env` содержит пароль локальной БД. Не перезаписывайте его после создания тома. Если задан `DATABASE_URL`, приложение и Alembic используют эту строку подключения вместо отдельных параметров.

Создайте администратора один раз командой `uv run python -m app.cli create-admin`. В интерфейсе администратора добавьте хотя бы одну активную категорию. Для API, интерфейса и фонового процесса используйте отдельные терминалы.

| Процесс | Команда из корня проекта |
|---|---|
| FastAPI | `uv run uvicorn app.main:app --reload --port 8000` |
| React | `cd frontend && npm install && npm run dev` |
| Очистка черновиков | `uv run python -m app.worker` |
| Один проход очистки | `uv run python -m app.worker --once` |

Откройте [localhost:5173](http://localhost:5173). Vite передаёт запросы `/api` в FastAPI. [Swagger](http://localhost:5173/api/docs) работает через тот же адрес. Если запускаете только API, укажите `PUBLIC_ORIGIN=http://127.0.0.1:8000` перед командой запуска и открывайте Swagger по адресу `http://127.0.0.1:8000/api/docs`.

Для остановки локальной БД и Redis выполните `docker compose -p intake-dev -f compose.dev.yaml down`.

## API и миграции

Базовый путь — `/api/v1`. При работе через Swagger сначала выполните GET `/auth/csrf`. Скопируйте значение `csrf_token` в поле `X-CSRF-Token` для POST `/auth/login`. После успешного входа повторите GET `/auth/csrf`. Новый токен нужен для всех POST, PATCH и DELETE. Сессия живёт 30 минут. При ответе 401 войдите повторно.

```mermaid
stateDiagram-v2
    [*] --> DRAFT
    DRAFT --> SUBMITTED: Отправить
    SUBMITTED --> IN_REVIEW: Начать рассмотрение
    IN_REVIEW --> CHANGES_REQUESTED: Запросить уточнения
    CHANGES_REQUESTED --> SUBMITTED: Исправить и отправить
    IN_REVIEW --> COMPLETED: Завершить
    IN_REVIEW --> REJECTED: Отклонить
```

Администратор может сменить проверяющего на любом из трёх этапов между отправкой и закрытием. Назначение сохраняет статус. POST `/requests/{request_id}/submit` принимает правки или отправляет сохранённую версию без тела запроса.

После изменения моделей создайте ревизию, проверьте операции upgrade и downgrade и примените миграцию к локальной БД.

```bash
uv run alembic revision --autogenerate -m "describe schema change"
uv run alembic upgrade head
uv run alembic check
```

После изменения маршрутов и схем обновите контракт. Проверьте соответствующие типы и вызовы в `frontend/src/api.ts`.

```bash
uv run python - <<'PY'
import json
from pathlib import Path
from app.main import app

schema = json.dumps(app.openapi(), ensure_ascii=False, indent=2, sort_keys=True)
Path("docs/openapi.json").write_text(schema + "\n", encoding="utf-8")
PY
```

## Бэкенд

По умолчанию тесты используют временную БД SQLite и fakeredis. Проверка конкурентного перехода статуса требует PostgreSQL.

```bash
uv run ruff check .
uv run python -m pytest -q
```

Для интеграционного прогона создайте отдельную БД в контейнере локальной разработки. Команда `createdb` выполняется один раз.

```bash
docker compose -p intake-dev -f compose.dev.yaml exec db createdb -U intake intake_test
```

**Тесты удаляют строки из таблиц приложения перед каждым сценарием.** Следующий пример рассчитан на отдельную БД `intake_test` и пароль, созданный в начале инструкции. Redis использует БД 15.

```bash
(
  set -e
  password=$(sed -n 's/^POSTGRES_PASSWORD=//p' .env)
  export TEST_DATABASE_URL="postgresql+asyncpg://intake:$password@127.0.0.1:55432/intake_test"
  export TEST_REDIS_URL=redis://127.0.0.1:56379/15
  DATABASE_URL="$TEST_DATABASE_URL" uv run alembic upgrade head
  uv run python -m pytest -q
)
```

## Фронтенд

Для проверки сборки выполните `cd frontend && npm install && npm run build` из корня проекта. Сквозной тест Playwright регистрирует нового клиента и проводит заявку до закрытия. Используйте отдельный стенд с активной категорией, администратором и проверяющим.

В каталоге `frontend` установите Chromium. Задайте адрес приложения и логины, затем введите пароли в терминале. По умолчанию Playwright открывает `http://localhost:8080`.

```bash
npx playwright install chromium
(
  export E2E_BASE_URL=http://localhost:8080
  export E2E_ADMIN_EMAIL=admin@example.com E2E_REVIEWER_EMAIL=reviewer@example.com
  read -rsp 'Пароль администратора: ' E2E_ADMIN_PASSWORD; echo
  read -rsp 'Пароль проверяющего: ' E2E_REVIEWER_PASSWORD; echo
  export E2E_ADMIN_PASSWORD E2E_REVIEWER_PASSWORD
  npm run e2e
)
```

Не публикуйте отчёты и трассировки Playwright с данными аккаунтов.
