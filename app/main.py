import asyncio
import logging
import os

# --- Logging setup first (no langchain deps) ---
_LOG_FMT = logging.Formatter("%(asctime)s %(levelname)s %(name)s — %(message)s")
_NOISY_LIBS = (
    "slack_sdk", "slack_bolt", "watchfiles", "httpx", "httpcore",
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
    for h in root.handlers[:]:
        root.removeHandler(h)
    _h = logging.StreamHandler()
    _h.setFormatter(_LOG_FMT)
    _h.setLevel(level)
    root.addHandler(_h)
    for _lib in _NOISY_LIBS:
        logging.getLogger(_lib).setLevel(logging.WARNING)


# --- Phoenix tracing: must be registered before any langchain/langgraph import ---
# auto_instrument=True patches modules at import time; if langchain loads first
# the instrumentation misses all spans. settings and phoenix.otel have no
# langchain deps so they are safe to import here.
from openinference.instrumentation.langchain import LangChainInstrumentor  # noqa: E402
from phoenix.otel import register as phoenix_register  # noqa: E402
from app.shared.config import settings  # noqa: E402

_configure_logging()  # import-time: covers first startup before uvicorn's own dictConfig

try:
    os.environ["PHOENIX_PROJECT_NAME"] = settings.phoenix_project_name
    os.environ["PHOENIX_COLLECTOR_ENDPOINT"] = settings.phoenix_collector_endpoint

    tracer_provider = phoenix_register(
        project_name=settings.phoenix_project_name,
        endpoint=settings.phoenix_collector_endpoint,
        verbose=False,
    )
    # Explicit instrument call — more reliable than auto_instrument=True which
    # depends on entry-point discovery and can silently find nothing.
    LangChainInstrumentor().instrument(tracer_provider=tracer_provider)
    logging.getLogger(__name__).info(
        "tracing: Phoenix project=%s at %s",
        settings.phoenix_project_name,
        settings.phoenix_collector_endpoint,
    )
except Exception as _tracing_err:
    logging.getLogger(__name__).warning("tracing: Phoenix init failed (non-fatal): %s", _tracing_err, exc_info=True)

# --- All other imports after register() so auto_instrument can patch them ---
from fastapi import FastAPI  # noqa: E402
from slack_bolt.adapter.socket_mode.async_handler import AsyncSocketModeHandler  # noqa: E402

from app.infrastructure.graph.graph import close_checkpointer, init_graph  # noqa: E402
from app.interfaces.api import findings, metrics, webhook  # noqa: E402
from app.infrastructure.databases.engine import init_db  # noqa: E402
from app.infrastructure.scheduler.poller import GitHubPoller  # noqa: E402
from app.interfaces.slack.app import slack_app  # noqa: E402
from app.interfaces.slack.commands import register_commands  # noqa: E402
from app.interfaces.slack.events import register_events  # noqa: E402

app = FastAPI(title="DevSec Agent", version="0.1.0")
app.include_router(webhook.router)
app.include_router(findings.router)
app.include_router(metrics.router)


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
