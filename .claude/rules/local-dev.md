# Local dev & run

## Migrations
```fish
# after editing app/domain/entities/entities.py
alembic revision --autogenerate -m "describe change"
alembic upgrade head
```
In Docker the `migrate` service runs `alembic upgrade head` automatically before `app`.

## Run locally
Slack uses **Socket Mode** — run only **one** instance per app token (local OR the Docker
`app` container, never both; they fight over events).

```fish
docker compose up -d db
docker compose stop app migrate

# DATABASE_URL MUST point at localhost — host "db" only resolves inside Docker
env DATABASE_URL=postgresql+asyncpg://devsec:devsec@localhost:5432/devsec \
  uvicorn app.main:app --reload --reload-dir app --port 8000
```

- `--reload-dir app`: repo is on `/mnt/d` (Windows 9p mount, slow); bare `--reload` also
  watches `.venv` → very slow start. Watch only `app`.
- Startup runs `init_db()` **before** Slack (`app/main.py`); if DB connect fails, Slack
  never connects and the bot goes silent. Confirm log:
  `DevSec Agent started — Slack Socket Mode + GitHub Poller active`.

## Docker
```fish
docker compose up -d --build app    # rebuild image with new code, recreate app
docker compose logs -f app
```
Code is baked in via `COPY . .` — a plain `docker compose up -d` does **not** pick up code
changes; you must `--build`.
