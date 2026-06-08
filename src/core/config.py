from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Database
    database_url: str = "postgresql+asyncpg://devsec:devsec@db:5432/devsec"

    # GitHub
    github_token: str
    github_owner: str
    github_repo: str

    # Gemini
    gemini_api_key: str
    gemini_model: str = "gemini-2.5-flash"

    # Slack
    slack_bot_token: str
    slack_app_token: str          # Socket Mode xbapp-...
    slack_signing_secret: str
    slack_notify_channel: str = "#security-alerts"

    # Webhook auth
    ci_webhook_token: str = ""

    # App
    app_env: str = "development"
    log_level: str = "INFO"


settings = Settings()
