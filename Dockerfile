FROM python:3.13-slim
RUN pip install --no-cache-dir uv==0.14.0
WORKDIR /srv/backend
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
ENV PATH=/srv/backend/.venv/bin:$PATH PYTHONUNBUFFERED=1
COPY alembic.ini ./
COPY app ./app
COPY migrations ./migrations
RUN useradd --system --no-create-home intake
USER intake
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
