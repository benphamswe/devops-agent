import asyncio
import logging

from fastapi import FastAPI
from slack_bolt.adapter.socket_mode.async_handler import AsyncSocketModeHandler

from app.infrastructure.graph.graph import close_checkpointer, init_graph
from app.interfaces.api import findings, webhook
from app.shared.config import settings
from app.infrastructure.databases.engine import init_db
from app.infrastructure.scheduler.poller import GitHubPoller
from app.interfaces.slack.app import slack_app
from app.interfaces.slack.commands import register_commands
from app.interfaces.slack.events import register_events

_LOG_FMT = logging.Formatter("%(asctime)s %(levelname)s %(name)s — %(message)s")
_NOISY_LIBS = (
    "slack_sdk", "watchfiles", "httpx", "httpcore",
    "urllib3", "requests", "asyncio", "multipart",
)


def _configure_logging() -> None:
    """Set up root logger and suppress noisy third-party libs.

    Called at import time AND again in the startup event so the config
    survives uvicorn's dictConfig call, which runs after app import and
    resets root-logger handlers on hot-reload.
    """
    level = getattr(logging, settings.log_level.upper(), logging.INFO)

    root = logging.getLogger()
    root.setLevel(level)

    # Replace handlers unconditionally — avoids duplicate lines and ensures
    # our format wins regardless of what uvicorn or prior basicConfig installed.
    for h in root.handlers[:]:
        root.removeHandler(h)
    _h = logging.StreamHandler()
    _h.setFormatter(_LOG_FMT)
    _h.setLevel(level)
    root.addHandler(_h)

    for _lib in _NOISY_LIBS:
        logging.getLogger(_lib).setLevel(logging.WARNING)


_configure_logging()  # import-time: covers first startup before uvicorn's own dictConfig

app = FastAPI(title="DevSec Agent", version="0.1.0")
app.include_router(webhook.router)
app.include_router(findings.router)


@app.get("/health")
async def health():
    return {"status": "ok"}


register_commands(slack_app)
register_events(slack_app)


@app.on_event("startup")
async def startup():
    _configure_logging()  # re-apply after uvicorn's dictConfig to restore our format/level
    await init_db()
    await init_graph()
    handler = AsyncSocketModeHandler(slack_app, settings.slack_app_token)
    asyncio.create_task(handler.start_async())
    if settings.enable_poller:
        asyncio.create_task(GitHubPoller().start())
    logging.getLogger(__name__).info(
        "DevSec Agent started — Slack Socket Mode + GitHub Poller %s",
        "active" if settings.enable_poller else "disabled",
    )


@app.on_event("shutdown")
async def shutdown():
    await close_checkpointer()
