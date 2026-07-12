from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Database
    database_url: str = "postgresql+asyncpg://devsec:devsec@db:5432/devsec"

    # GitHub
    github_token: str
    github_owner: str
    github_repo: str

    # Active provider — deepseek | gemini | openai | anthropic | ollama | mistral | groq | openrouter | grok | litellm | lmstudio
    llm_provider: str = "deepseek"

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

    # Ollama (local — no API key required)
    ollama_base_url: str = "http://localhost:11434/v1"
    ollama_model: str = "llama3.2"

    # Mistral
    mistral_api_key: str = ""
    mistral_model: str = "mistral-large-latest"

    # Groq
    groq_api_key: str = ""
    groq_model: str = "llama-3.1-70b-versatile"

    # OpenRouter
    openrouter_api_key: str = ""
    openrouter_model: str = "openai/gpt-4o"

    # Grok (xAI)
    grok_api_key: str = ""
    grok_model: str = "grok-beta"

    # LiteLLM proxy
    litellm_base_url: str = ""
    litellm_api_key: str = ""
    litellm_model: str = "gpt-4o"

    # LM Studio (local — no API key required)
    lmstudio_base_url: str = "http://localhost:1234/v1"
    lmstudio_model: str = "local-model"

    # Slack
    slack_bot_token: str
    slack_app_token: str          # Socket Mode xbapp-...
    slack_signing_secret: str
    slack_notify_channel: str = "#security-alerts"
    # Maps a GitHub login -> Slack member ID (e.g. "U12345") so notifications can
    # @-mention the pusher. JSON object in the env var; unmapped logins get no mention.
    github_to_slack: dict[str, str] = {}

    # Webhook auth
    ci_webhook_token: str = ""
    github_webhook_secret: str = ""   # HMAC-SHA256 secret for GitHub PR webhooks

    # Poller
    enable_poller: bool = True
    polling_interval_seconds: int = 300
    polling_workflow_name: str = ""   # empty = all workflows
    polling_branch: str = "main"

    # Agent intelligence (triage / verification / RAG / correlation)
    triage_code_context_lines: int = 40   # +/- lines of source fed to the triage LLM
    similarity_top_k: int = 5             # RAG: max precedents retrieved per finding
    correlation_max_findings: int = 200   # correlation: max findings scanned per call

    # E2B sandbox (https://e2b.dev — free 100h/month)
    e2b_api_key: str = ""

    # Jina AI embeddings (free 1M tokens/month — https://jina.ai)
    jina_api_key: str = ""

    # RAG retrieval backend
    rag_backend: str = "pgvector"            # pgvector | lexical
    embedding_provider: str = "jina"         # jina | gemini | openai
    embedding_model: str = "jina-embeddings-v3"
    embedding_dim: int = 768                 # jina-embeddings-v3=768; openai 3-small=1536; gemini-embedding-001=768
    # Base URL for non-OpenAI providers (jina, gemini).
    embedding_base_url: str = "https://api.jina.ai/v1/"

    # Context window management
    agent_max_messages: int = 40

    # Pentest engine
    # Comma-separated list of allowed target domains (e.g. "example.com,staging.example.com").
    # Empty string = no restriction (dev mode only — always set this in production).
    pentest_allowed_scopes: list[str] = []
    # Maximum wall-clock time (seconds) per scan mode.
    # full scans cover 30+ checks across many URLs — budget 30 min.
    pentest_scan_timeout_quick: int = 300
    pentest_scan_timeout_standard: int = 900
    pentest_scan_timeout_full: int = 1800
    # Directory where HTML reports are saved (one file per scan_id).
    pentest_reports_dir: str = "pentest_reports"

    # Observability — Arize Phoenix
    phoenix_collector_endpoint: str = "http://localhost:6006/v1/traces"
    phoenix_project_name: str = "devsec-agent"

    # App
    app_env: str = "development"
    log_level: str = "DEBUG"


settings = Settings()
