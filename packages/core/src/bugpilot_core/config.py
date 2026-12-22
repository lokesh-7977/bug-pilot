from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

ProviderName = Literal["gemini", "openai", "anthropic", "ollama"]
# People save these in the dashboard. The database holds them, with the keys encrypted, and
# connections.apply adds them. The environment is never asked, so no key can stay behind there.
SAVED = frozenset({
    "ai_provider", "ai_model", "ai_api_key", "ai_base_url", "ai_max_token_rate",
    "allow_model_calls", "github_token", "github_repositories", "qdrant_api_key",
})
BASE_URLS = {"openai": "https://api.openai.com/v1", "ollama": "http://localhost:11434/v1"}


@dataclass(frozen=True)
class AiSettings:
    provider: ProviderName
    model: str
    key: str
    base_url: str
    # US dollars for a million tokens, at least the highest of the input and output price.
    rate: Decimal


class WithoutKeys(PydanticBaseSettingsSource):
    """The environment or the .env file, without what belongs in the database."""
    def __init__(self, settings_cls: type[BaseSettings], source: PydanticBaseSettingsSource):
        super().__init__(settings_cls)
        self.source = source

    def get_field_value(self, field, field_name):
        return self.source.get_field_value(field, field_name)

    def __call__(self) -> dict:
        return {name: value for name, value in self.source().items() if name not in SAVED}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: str = "postgresql+psycopg://bugpilot:bugpilot@127.0.0.1:5432/bugpilot"
    redis_url: str = "redis://127.0.0.1:6379/0"
    # The AI model. Not from the environment: see SAVED.
    ai_provider: ProviderName = "gemini"
    ai_model: str = ""
    ai_api_key: str = ""
    # For Ollama, a proxy, or another server with the OpenAI interface.
    ai_base_url: str = ""
    ai_max_token_rate: Decimal | None = Field(default=None, ge=0)
    allow_model_calls: bool = False
    max_authorized_run_cost_usd: Decimal = Field(default=Decimal("0.10"), ge=0, le=10)
    # This release deliberately supports only operator-configured disposable local targets.
    trusted_local_mode: bool = False
    allowed_origins: str = "http://localhost:3001"
    external_link_origins: str = ""
    artifact_dir: Path = Path("artifacts")
    web_origin: str = "http://localhost:3000"
    github_token: str = ""
    github_repositories: str = ""
    qdrant_url: str = "http://127.0.0.1:6333"
    qdrant_api_key: str = ""
    qdrant_collection: str = "bugpilot_knowledge"
    # Run each generated regression once to prove that it fails on the reproduced defect.
    execute_regressions: bool = True
    # Days to keep run artifacts after a run ends. 0 keeps them until removed by the operator.
    artifact_retention_days: int = Field(default=0, ge=0, le=3650)
    # Space for the files of all runs. The oldest are removed first. 0 sets no limit.
    artifact_quota_mb: int = Field(default=0, ge=0, le=10_000_000)
    # Queued, running or paused runs allowed at once for each non-operator user.
    max_active_runs_per_user: int = Field(default=3, ge=1, le=100)
    # Counted for each caller in each API process. 0 disables the limit.
    api_requests_per_minute: int = Field(default=300, ge=0, le=100_000)
    log_level: str = "INFO"
    session_state_dir: Path = Path("private/sessions")
    session_state_encryption_key: str = ""

    @classmethod
    def settings_customise_sources(
        cls, settings_cls, init_settings, env_settings, dotenv_settings, file_secret_settings,
    ):
        return (init_settings, WithoutKeys(settings_cls, env_settings),
                WithoutKeys(settings_cls, dotenv_settings))

    @property
    def ai(self) -> AiSettings:
        return AiSettings(
            self.ai_provider, self.ai_model, self.ai_api_key,
            self.ai_base_url or BASE_URLS.get(self.ai_provider, ""),
            self.ai_max_token_rate or Decimal(0))

    def ai_blocked(self) -> str | None:
        """What is missing before a model may be used. None when everything is set."""
        ai = self.ai
        if not ai.model:
            return "Choose a model under Integrations"
        if ai.provider != "ollama":  # Runs on your own computer, without a key and a price.
            if not ai.key:
                return "Save an API key under Integrations"
            if ai.rate <= 0:
                return "Enter the price of the model under Integrations, to keep the spending limit"
        if not self.allow_model_calls:
            return "Allow paid requests under Integrations"
        return None

    @property
    def origins(self) -> set[str]:
        return {s.strip().rstrip("/") for s in self.allowed_origins.split(",") if s.strip()}
