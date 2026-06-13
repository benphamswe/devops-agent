from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Database
    database_url: str = "postgresql+asyncpg://devsec:devsec@db:5432/devsec"

    # GitHub
    github_token: str
    github_owner: str
    github_repo: str

    # Active provider for LangGraph agents
    llm_provider: str = "deepseek"   # deepseek | gemini | openai | anthropic

    # DeepSeek
    deepseek_api_key: str = ""
    deepseek_model: str = "deepseek-chat"

    # Gemini (also used by tools.py for dependency parsing)
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"

    # OpenAI
    openai_api_key: str = ""
    openai_model: str = "gpt-4o"

    # Anthropic
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-opus-4-8"

    # Slack
    slack_bot_token: str
    slack_app_token: str          # Socket Mode xbapp-...
    slack_signing_secret: str
    slack_notify_channel: str = "#security-alerts"

    # Webhook auth
    ci_webhook_token: str = ""
    github_webhook_secret: str = ""   # HMAC-SHA256 secret for GitHub PR webhooks

    # Poller
    polling_interval_seconds: int = 300
    polling_workflow_name: str = ""   # empty = all workflows
    polling_branch: str = "main"

    # App
    app_env: str = "development"
    log_level: str = "INFO"


settings = Settings()
