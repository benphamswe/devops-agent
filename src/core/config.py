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

    # Agent intelligence (triage / verification / RAG / correlation)
    triage_code_context_lines: int = 40   # +/- lines of source fed to the triage LLM
    similarity_top_k: int = 5             # RAG: max precedents retrieved per finding
    correlation_max_findings: int = 200   # correlation: max findings scanned per call

    # RAG retrieval backend
    rag_backend: str = "pgvector"            # pgvector | lexical
    embedding_provider: str = "gemini"       # gemini | openai (must have the matching key)
    embedding_model: str = "text-embedding-004"
    embedding_dim: int = 768                 # gemini text-embedding-004=768, openai 3-small=1536
    # Gemini OpenAI-compatible embeddings endpoint (reuses gemini_api_key).
    embedding_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"

    # App
    app_env: str = "development"
    log_level: str = "INFO"


settings = Settings()
