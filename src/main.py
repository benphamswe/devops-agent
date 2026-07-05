import asyncio
import logging

from fastapi import FastAPI
from slack_bolt.adapter.socket_mode.async_handler import AsyncSocketModeHandler

from .agent.graph import init_graph
from .api import findings, webhook
from .core.config import settings
from .core.db import init_db
from .services.poller import GitHubPoller
from .slack.app import slack_app
from .slack.commands import register_commands
from .slack.events import register_events

logging.basicConfig(
    level=settings.log_level,
    format="%(asctime)s %(levelname)s %(name)s — %(message)s",
)

# Third-party libraries that are very verbose at DEBUG — cap them at WARNING
# so app/pentest logs remain readable when LOG_LEVEL=DEBUG.
for _noisy in (
    "slack_sdk",
    "watchfiles",
    "httpx",
    "httpcore",
    "urllib3",
    "requests",
    "asyncio",
    "multipart",
):
    logging.getLogger(_noisy).setLevel(logging.WARNING)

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
    await init_db()
    await init_graph()
    handler = AsyncSocketModeHandler(slack_app, settings.slack_app_token)
    asyncio.create_task(handler.start_async())
    asyncio.create_task(GitHubPoller().start())
    logging.getLogger(__name__).info("DevSec Agent started — Slack Socket Mode + GitHub Poller active")
