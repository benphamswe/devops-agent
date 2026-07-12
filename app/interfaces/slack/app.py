from slack_bolt.async_app import AsyncApp

from app.shared.config import settings

slack_app = AsyncApp(
    token=settings.slack_bot_token,
    signing_secret=settings.slack_signing_secret,
)
