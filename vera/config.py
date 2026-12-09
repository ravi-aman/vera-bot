"""Runtime configuration — everything comes from environment variables (no secrets in code)."""
from __future__ import annotations

import os


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _env_float(name: str, default: float) -> float:
    try:
        return float(_env(name, str(default)))
    except ValueError:
        return default


NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"
NVIDIA_DEFAULT_MODEL = "nvidia/nemotron-3.5-super-vl-120b-a12b"


class Settings:
    # Identity (GET /v1/metadata)
    team_name: str = _env("TEAM_NAME", "Team Vera+")
    team_members: list[str] = [m.strip() for m in _env("TEAM_MEMBERS", "Participant").split(",") if m.strip()]
    contact_email: str = _env("CONTACT_EMAIL", "team@example.com")
    bot_version: str = _env("BOT_VERSION", "1.0.0")
    submitted_at: str = _env("SUBMITTED_AT", "2026-12-09T00:00:00Z")

    # Optional LLM polish layer (OpenAI-compatible chat/completions).
    # Default provider is NVIDIA NIM (integrate.api.nvidia.com); any OpenAI-compatible
    # endpoint works by setting LLM_BASE_URL / LLM_MODEL.
    llm_api_key: str = _env("LLM_API_KEY") or _env("NVIDIA_API_KEY") or _env("OPENAI_API_KEY")
    llm_base_url: str = _env("LLM_BASE_URL", NVIDIA_BASE_URL).rstrip("/")
    llm_model: str = _env("LLM_MODEL", NVIDIA_DEFAULT_MODEL)
    llm_timeout_s: float = _env_float("LLM_TIMEOUT_S", 5.0)
    llm_max_concurrency: int = int(_env_float("LLM_MAX_CONCURRENCY", 3))
    llm_enabled: bool = _env("LLM_ENABLED", "auto").lower() != "false"

    # Operational budgets
    tick_budget_s: float = _env_float("TICK_BUDGET_S", 8.0)
    max_actions_per_tick: int = 20

    # "trust_judge": a trigger listed in available_triggers is treated as active even if
    # its expires_at is behind the judge's `now` (the local simulator uses wall-clock time).
    # "strict": expired triggers are never sent.
    expiry_policy: str = _env("EXPIRY_POLICY", "trust_judge").lower()

    # Optional SQLite write-through persistence ("" = memory only)
    sqlite_path: str = _env("SQLITE_PATH", "")

    @property
    def llm_active(self) -> bool:
        return bool(self.llm_enabled and self.llm_api_key)

    @property
    def llm_supports_json_mode(self) -> bool:
        # OpenAI honours response_format=json_object; other providers may reject it.
        return "api.openai.com" in self.llm_base_url

    @property
    def llm_is_nvidia(self) -> bool:
        return "nvidia.com" in self.llm_base_url


settings = Settings()
